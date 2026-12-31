// SPDX-License-Identifier: GPL-2.0-or-later
//! Boot-owned page table. USB never supplies paths, offsets or allocation sizes.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

const PAGE: usize = 4 << 20;
const COUNT: usize = 1024;
const MAX: usize = PAGE + 65536;
const HEADER: usize = 68;
const WIRE_LIMIT: usize = 1280 << 20;
const BLOCK: usize = 4096;

trait Loader {
    fn read(&mut self, bytes: &mut [u8]) -> bool;
    fn verify(&mut self, bytes: &[u8], digest: &[u8]) -> bool;
    fn decode(&mut self, bytes: &[u8], raw: &mut [u8]) -> bool;
    fn write(&mut self, offset: usize, bytes: &[u8]) -> bool;
    fn reread(&mut self, offset: usize, bytes: &mut [u8]) -> bool;
}

fn restore(
    io: &mut impl Loader,
    plan: &[u8],
    wire: &mut [u8],
    raw: &mut [u8],
    count: usize,
) -> Result<usize, i32> {
    if count == 0
        || count > COUNT
        || plan.len() != count * HEADER
        || wire.len() != MAX
        || raw.len() != PAGE
    {
        return Err(21);
    }
    let mut total = 0;
    for (index, entry) in plan.chunks_exact(HEADER).enumerate() {
        let start = index * PAGE;
        let mut length = [0; 4];
        if !io.read(&mut length) || length != entry[..4] {
            return Err(22);
        }
        let n = u32::from_le_bytes(length) as usize;
        total += n + 4;
        if n > MAX || total > WIRE_LIMIT {
            return Err(23);
        }
        if n != 0 {
            let data = &mut wire[..n];
            if !io.read(data) || !io.verify(data, &entry[4..36]) {
                return Err(24);
            }
            if !io.decode(data, raw) || !io.verify(raw, &entry[36..]) {
                return Err(25);
            }
            // Skip holes including partially populated ext4 block groups.
            let mut run = 0;
            for (i, block) in raw.chunks_exact(BLOCK).enumerate() {
                let end = i * BLOCK;
                if block == [0; BLOCK] {
                    if run < end && !io.write(start + run, &raw[run..end]) {
                        return Err(26);
                    }
                    run = end + BLOCK;
                }
            }
            if run < PAGE && !io.write(start + run, &raw[run..]) {
                return Err(26);
            }
        }
        // Also read back all implicit holes before attaching a loop device.
        if !io.reread(start, raw) || !io.verify(raw, &entry[36..]) {
            return Err(27);
        }
    }
    Ok(total)
}

#[cfg(not(test))]
mod linux {
    use super::*;

    unsafe extern "C" {
        fn layer_read(ptr: *mut u8, n: usize) -> bool;
        fn layer_digest(ptr: *const u8, n: usize, pin: *const u8) -> bool;
        fn layer_decode(ptr: *const u8, n: usize, raw: *mut u8) -> bool;
        fn layer_write(fd: i32, ptr: *const u8, n: usize, offset: usize) -> bool;
        fn layer_reread(fd: i32, ptr: *mut u8, n: usize, offset: usize) -> bool;
    }

    struct Disk(i32);
    impl Loader for Disk {
        // Each call borrows a slice synchronously. No C callback retains a pointer.
        fn read(&mut self, b: &mut [u8]) -> bool {
            unsafe { layer_read(b.as_mut_ptr(), b.len()) }
        }
        fn verify(&mut self, b: &[u8], pin: &[u8]) -> bool {
            pin.len() == 32 && unsafe { layer_digest(b.as_ptr(), b.len(), pin.as_ptr()) }
        }
        fn decode(&mut self, b: &[u8], raw: &mut [u8]) -> bool {
            raw.len() == PAGE && unsafe { layer_decode(b.as_ptr(), b.len(), raw.as_mut_ptr()) }
        }
        fn write(&mut self, offset: usize, b: &[u8]) -> bool {
            unsafe { layer_write(self.0, b.as_ptr(), b.len(), offset) }
        }
        fn reread(&mut self, offset: usize, b: &mut [u8]) -> bool {
            unsafe { layer_reread(self.0, b.as_mut_ptr(), b.len(), offset) }
        }
    }

    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn restore_pr13(
        fd: i32,
        plan: *const u8,
        count: usize,
        wire: &mut [u8; MAX],
        raw: &mut [u8; PAGE],
        total: &mut usize,
    ) -> i32 {
        if plan.is_null() || count == 0 || count > COUNT {
            return 21;
        }
        // SAFETY: Caller passes a valid boot-owned plan buffer of count * HEADER bytes.
        let plan_slice = unsafe { core::slice::from_raw_parts(plan, count * HEADER) };
        match restore(&mut Disk(fd), plan_slice, wire, raw, count) {
            Ok(n) => {
                *total = n;
                0
            }
            Err(rc) => rc,
        }
    }
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    unsafe { abort() }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Fake {
        input: std::io::Cursor<Vec<u8>>,
        disk: Vec<u8>,
        writes: Vec<(usize, usize)>,
        damaged: bool,
        decoded: bool,
    }

    impl Loader for Fake {
        fn read(&mut self, bytes: &mut [u8]) -> bool {
            std::io::Read::read_exact(&mut self.input, bytes).is_ok()
        }
        fn verify(&mut self, bytes: &[u8], digest: &[u8]) -> bool {
            bytes[0] == digest[0]
        }
        fn decode(&mut self, bytes: &[u8], raw: &mut [u8]) -> bool {
            self.decoded = true;
            raw.fill(0);
            raw[0] = bytes[0];
            raw[PAGE - 1] = 1;
            true
        }
        fn write(&mut self, offset: usize, bytes: &[u8]) -> bool {
            self.writes.push((offset, bytes.len()));
            self.disk[offset..offset + bytes.len()].copy_from_slice(bytes);
            true
        }
        fn reread(&mut self, offset: usize, bytes: &mut [u8]) -> bool {
            bytes.copy_from_slice(&self.disk[offset..offset + PAGE]);
            if self.damaged {
                bytes[0] ^= 1;
            }
            true
        }
    }

    fn sample() -> (Fake, Vec<u8>) {
        let mut plan = vec![0; 2 * HEADER];
        plan[HEADER] = 1;
        plan[HEADER + 4] = 7;
        plan[HEADER + 36] = 7;
        (
            Fake {
                input: std::io::Cursor::new(vec![0, 0, 0, 0, 1, 0, 0, 0, 7]),
                disk: vec![0; 2 * PAGE],
                writes: vec![],
                damaged: false,
                decoded: false,
            },
            plan,
        )
    }
    fn run(disk: &mut Fake, plan: &[u8]) -> Result<usize, i32> {
        restore(disk, plan, &mut vec![0; MAX], &mut vec![0; PAGE], 2)
    }
    #[test]
    fn preserve_holes_and_offsets() {
        let (mut disk, plan) = sample();
        assert_eq!(run(&mut disk, &plan), Ok(9));
        assert_eq!(disk.writes, vec![(PAGE, BLOCK), (2 * PAGE - BLOCK, BLOCK)]);
    }
    #[test]
    fn variable_page_counts_single_and_trimmed() {
        let mut plan = vec![0; HEADER];
        plan[0] = 1;
        plan[4] = 9;
        plan[36] = 9;
        let mut disk = Fake {
            input: std::io::Cursor::new(vec![1, 0, 0, 0, 9]),
            disk: vec![0; PAGE],
            writes: vec![],
            damaged: false,
            decoded: false,
        };
        assert_eq!(restore(&mut disk, &plan, &mut vec![0; MAX], &mut vec![0; PAGE], 1), Ok(5));
        assert_eq!(disk.writes, vec![(0, BLOCK), (PAGE - BLOCK, BLOCK)]);

        let mut plan3 = vec![0; 3 * HEADER];
        plan3[HEADER] = 1;
        plan3[HEADER + 4] = 7;
        plan3[HEADER + 36] = 7;
        let mut disk3 = Fake {
            input: std::io::Cursor::new(vec![0, 0, 0, 0, 1, 0, 0, 0, 7, 0, 0, 0, 0]),
            disk: vec![0; 3 * PAGE],
            writes: vec![],
            damaged: false,
            decoded: false,
        };
        assert_eq!(restore(&mut disk3, &plan3, &mut vec![0; MAX], &mut vec![0; PAGE], 3), Ok(13));
    }
    #[test]
    fn reject_invalid_page_count() {
        let (mut disk, plan) = sample();
        let mut wire = vec![0; MAX];
        let mut raw = vec![0; PAGE];
        assert_eq!(restore(&mut disk, &[], &mut wire, &mut raw, 0), Err(21));
        assert_eq!(restore(&mut disk, &plan, &mut wire, &mut raw, COUNT + 1), Err(21));
        assert_eq!(restore(&mut disk, &plan[..HEADER], &mut wire, &mut raw, 2), Err(21));
    }
    #[test]
    fn reject_untrusted_input_before_decode() {
        for (index, code) in [(0, 22), (8, 24)] {
            let (mut disk, plan) = sample();
            disk.input.get_mut()[index] ^= 1;
            assert_eq!(run(&mut disk, &plan), Err(code));
            assert!(!disk.decoded && disk.writes.is_empty());
        }
    }
    #[test]
    fn reject_readback_and_wrong_plaintext() {
        let (mut disk, plan) = sample();
        disk.damaged = true;
        assert_eq!(run(&mut disk, &plan), Err(27));
        let (mut disk, mut plan) = sample();
        plan[HEADER + 36] ^= 1;
        assert_eq!(run(&mut disk, &plan), Err(25));
        assert!(disk.writes.is_empty());
    }
}

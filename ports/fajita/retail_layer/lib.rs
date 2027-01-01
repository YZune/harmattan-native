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

// Only a partition has final page padding. Bound the whole transfer before
// reading any bytes so even an invalid plan cannot cross into the next bank.
fn load(
    io: &mut impl Loader, plan: &[u8], wire: &mut [u8], raw: &mut [u8],
    count: usize, limit: usize,
) -> Result<usize, i32> {
    if limit != 0 {
        let mut remaining = limit - limit % BLOCK;
        for entry in plan.chunks_exact(HEADER) {
            let n = u32::from_le_bytes(entry[..4].try_into().unwrap()) as usize;
            if n > MAX || n + 4 > remaining {
                return Err(23);
            }
            remaining -= n + 4;
        }
    }
    let n = restore(io, plan, wire, raw, count)?;
    if limit != 0 {
        let pad = &mut wire[..n.next_multiple_of(BLOCK) - n];
        if !pad.is_empty() && (!io.read(pad) || pad.iter().any(|&byte| byte != 0)) {
            return Err(29);
        }
    }
    Ok(n)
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

#[cfg(any(test, pr13_overlay))]
mod masks {
    use core::ffi::CStr;

    const ENOENT: i32 = 2;
    const EEXIST: i32 = 17;
    const PATH_MAX: usize = 255;

    pub trait Directory: Sized {
        fn mkdir(&self, name: &CStr) -> i32;
        fn child(&self, name: &CStr) -> Option<Self>;
        fn whiteout(&self, name: &CStr) -> bool;
        fn lstat(&self, name: &CStr) -> i32;
    }

    /// The boot image supplies sorted, newline-terminated relative paths.
    /// Validate every component before changing the board layer. Check the
    /// same list after mount, accepting ENOENT only for the final component.
    pub fn apply(root: &impl Directory, data: &[u8], verify: bool) -> Option<usize> {
        let lines = data.strip_suffix(b"\n")?.split(|&c| c == b'\n');
        let mut previous: &[u8] = b"";
        for path in lines.clone() {
            if path <= previous
                || path.len() > PATH_MAX
                || path.split(|&c| c == b'/').any(|part| {
                    matches!(part, b"" | b"." | b"..")
                        || !part.iter().all(|&c| {
                            c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_' | b'.' | b'+')
                        })
                })
            {
                return None;
            }
            previous = path;
        }
        let mut count = 0;
        let mut buffer = [0; PATH_MAX + 1];
        for path in lines {
            let mut parent = None;
            let mut parts = path.split(|&c| c == b'/').peekable();
            while let Some(part) = parts.next() {
                buffer[..part.len()].copy_from_slice(part);
                buffer[part.len()] = 0;
                let name = CStr::from_bytes_with_nul(&buffer[..=part.len()]).ok()?;
                let dir = parent.as_ref().unwrap_or(root);
                if parts.peek().is_some() {
                    if !verify && !matches!(dir.mkdir(name), 0 | EEXIST) {
                        return None;
                    }
                    parent = Some(dir.child(name)?);
                } else if (verify && dir.lstat(name) != ENOENT) || (!verify && !dir.whiteout(name)) {
                    return None;
                }
            }
            count += 1;
        }
        Some(count)
    }
}

#[cfg(not(test))]
mod linux {
    use super::*;

    #[cfg(pr13_overlay)]
    mod overlay {
        use super::*;
        use core::ffi::{CStr, c_char};

        unsafe extern "C" {
            fn layer_mkdir(parent: i32, name: *const c_char) -> i32;
            fn layer_child(parent: i32, name: *const c_char) -> i32;
            fn layer_whiteout(parent: i32, name: *const c_char) -> bool;
            fn layer_lstat(parent: i32, name: *const c_char) -> i32;
            fn close(fd: i32) -> i32;
        }

        struct Dir(i32);
        impl Drop for Dir {
            fn drop(&mut self) {
                unsafe { close(self.0) };
            }
        }

        impl masks::Directory for Dir {
            fn mkdir(&self, name: &CStr) -> i32 {
                unsafe { layer_mkdir(self.0, name.as_ptr()) }
            }
            fn child(&self, name: &CStr) -> Option<Self> {
                let fd = unsafe { layer_child(self.0, name.as_ptr()) };
                (fd >= 0).then(|| Self(fd))
            }
            fn whiteout(&self, name: &CStr) -> bool {
                unsafe { layer_whiteout(self.0, name.as_ptr()) }
            }
            fn lstat(&self, name: &CStr) -> i32 {
                unsafe { layer_lstat(self.0, name.as_ptr()) }
            }
        }

        #[unsafe(no_mangle)]
        pub unsafe extern "C" fn pr13_whiteouts(
            fd: i32,
            data: *const u8,
            len: usize,
            verify: bool,
        ) -> usize {
            if fd < 0 {
                return 0;
            }
            let root = Dir(fd);
            if data.is_null() || len == 0 || len > PAGE {
                return 0;
            }
            // SAFETY: C transfers the root fd and borrows the decoded page buffer for this call.
            let list = unsafe { core::slice::from_raw_parts(data, len) };
            masks::apply(&root, list, verify).unwrap_or(0)
        }
    }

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
        limit: usize,
    ) -> i32 {
        if plan.is_null() || count == 0 || count > COUNT {
            return 21;
        }
        // SAFETY: Caller passes a valid boot-owned plan buffer of count * HEADER bytes.
        let plan_slice = unsafe { core::slice::from_raw_parts(plan, count * HEADER) };
        match load(&mut Disk(fd), plan_slice, wire, raw, count, limit) {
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
    use std::{cell::RefCell, ffi::CStr};

    struct Parent<'a> {
        path: String,
        leaves: &'a RefCell<Vec<String>>,
        last_status: i32,
    }

    impl masks::Directory for Parent<'_> {
        fn mkdir(&self, name: &CStr) -> i32 {
            match name.to_bytes() {
                b"etc" => 17, // Existing board directory
                b"denied" => 13,
                _ => 0,
            }
        }
        fn child(&self, name: &CStr) -> Option<Self> {
            (name != c"link").then(|| Self {
                path: format!("{}/{}/", self.path.trim_end_matches('/'), name.to_str().unwrap()),
                ..*self
            })
        }
        fn whiteout(&self, name: &CStr) -> bool {
            self.leaves.borrow_mut().push(format!("mask {}{}", self.path, name.to_str().unwrap()));
            name != c"failed"
        }
        fn lstat(&self, name: &CStr) -> i32 {
            self.leaves.borrow_mut().push(format!("stat {}{}", self.path, name.to_str().unwrap()));
            if name == c"last" { self.last_status } else { 2 }
        }
    }

    #[test]
    fn confirm_every_mask_including_the_last_on_the_merged_root() {
        let leaves = RefCell::new(vec![]);
        let data = b"etc/init/early.conf\netc/init/xsession/late.conf\nusr/sbin/last\n";
        for status in [2, 0, 1, 13, 20, 40] {
            let root = Parent { path: String::new(), leaves: &leaves, last_status: status };
            assert_eq!(masks::apply(&root, data, false), Some(3));
            assert_eq!(masks::apply(&root, data, true), (status == 2).then_some(3));
            assert_eq!(leaves.take(), [
                "mask /etc/init/early.conf",
                "mask /etc/init/xsession/late.conf",
                "mask /usr/sbin/last",
                "stat /etc/init/early.conf",
                "stat /etc/init/xsession/late.conf",
                "stat /usr/sbin/last",
            ]);
        }
    }

    #[test]
    fn invalid_mask_plans_and_unsafe_parents_fail_closed() {
        let leaves = RefCell::new(vec![]);
        let root = Parent { path: String::new(), leaves: &leaves, last_status: 2 };
        for plan in [
            &b""[..], b"\n", b"a\na\n", b"b\na\n", b"/a\n", b"a//b\n", b"a/\n",
            b"a\nb/..\n", b"a/./b\n", b"a/../b\n", b"a\nb", b"a\0b\n", b"a\r\n",
            b"a\n\nb\n", b"a\nb c\n", b"a/\xff\n", b"link/x\n",
            &[&[b'a'; 256][..], b"\n"].concat(),
        ] {
            assert_eq!(masks::apply(&root, plan, false), None, "{plan:?}");
            assert_eq!(masks::apply(&root, plan, true), None, "{plan:?}");
        }
        assert_eq!(masks::apply(&root, b"denied/x\n", false), None);
        assert!(leaves.borrow().is_empty());
        assert_eq!(masks::apply(&root, b"etc/failed\n", false), None);
    }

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
    fn partition_limit_and_padding_are_not_usb_input() {
        for (limit, len, last, expected) in [
            (0, 9, 7, Ok(9)),
            (BLOCK, BLOCK, 0, Ok(9)),
            (BLOCK - 1, BLOCK, 0, Err(23)),
            (BLOCK, BLOCK - 1, 0, Err(29)),
            (BLOCK, BLOCK, 1, Err(29)),
        ] {
            let (mut disk, plan) = sample();
            disk.input.get_mut().resize(len, 0);
            disk.input.get_mut()[len - 1] = last;
            let result = load(&mut disk, &plan, &mut vec![0; MAX], &mut vec![0; PAGE], 2, limit);
            assert_eq!(result, expected);
            if expected == Err(23) {
                assert_eq!(disk.input.position(), 0);
            }
        }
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

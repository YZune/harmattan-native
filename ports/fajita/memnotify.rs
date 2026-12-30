// SPDX-License-Identifier: GPL-2.0-or-later
//! Back the two cgroup-v1 subscriptions in default.mn and applifed.mn.
//! The 6T has no separate N9 standby pool. Use Linux MemAvailable and
//! MemTotal in KiB so PR1.3's unsigned 32-bit threshold cannot overflow.
#![cfg_attr(not(test), no_std)]

// The library compares the configured limit against a signed 32-bit
// sysinfo sum. Use the same unit as the two virtual counter files.
#[unsafe(no_mangle)]
pub extern "C" fn mn_kib(count: u32, unit: u32) -> u32 {
    ((count as u64 * unit as u64) >> 10).min(i32::MAX as u64) as u32
}

fn decimal(bytes: &[u8]) -> Option<u32> {
    if bytes.is_empty() {
        return None;
    }
    bytes.iter().try_fold(0u32, |v, c| {
        let n = c.wrapping_sub(b'0');
        if n > 9 {
            return None;
        }
        v.checked_mul(10)?.checked_add(n as u32)
    })
}

fn memory(data: &[u8]) -> Option<(u32, u32)> {
    let value = |name: &[u8]| {
        let line = data
            .split(|&c| c == b'\n')
            .find_map(|l| l.strip_prefix(name))?;
        let mut fields = line
            .split(|c| c.is_ascii_whitespace())
            .filter(|s| !s.is_empty());
        let n = decimal(fields.next()?)?;
        (fields.next()? == b"kB" && fields.next().is_none()).then_some(n)
    };
    let total = value(b"MemTotal:")?;
    let available = value(b"MemAvailable:")?;
    (total > 0 && available <= total).then_some((total, total.wrapping_sub(available)))
}

fn registration(line: &[u8], total: u32) -> Option<(i32, i32, u32)> {
    // The library calls enable twice at boot. A FIFO can coalesce both
    // dprintf("%d %d %u") writes without a delimiter. Each record has two
    // spaces. Only fold byte-identical copies of the same subscription.
    let spaces = line.iter().filter(|&&c| c == b' ').count();
    if spaces == 0 || spaces % 2 != 0 {
        return None;
    }
    let width = line.len().checked_div(spaces / 2)?;
    let (record, mut rest) = line.split_at_checked(width)?;
    if record.is_empty() {
        return None;
    }
    while !rest.is_empty() {
        rest = rest.strip_prefix(record)?;
    }
    let mut fields = record.split(|&c| c == b' ');
    let event = decimal(fields.next()?)?;
    let sensor = decimal(fields.next()?)?;
    let limit = decimal(fields.next()?)?;
    if event < 3
        || sensor < 3
        || event == sensor
        || event > i32::MAX as u32
        || sensor > i32::MAX as u32
        || fields.next().is_some()
        || limit == 0
        || limit > total
    {
        return None;
    }
    Some((event as i32, sensor as i32, limit))
}

#[derive(Default)]
struct Watch {
    threshold: u32,
    low: bool,
}

impl Watch {
    fn update(&mut self, used: u32) -> bool {
        let low = self.threshold != 0 && used >= self.threshold;
        let changed = low != self.low;
        self.low = low;
        changed
    }
}

#[cfg(not(test))]
mod device {
    use super::*;
    unsafe extern "C" {
        fn mn_read(buf: *mut u8, size: usize, control: i32) -> i32;
        fn mn_publish(total: u32, used: u32) -> i32;
        fn mn_register(slot: i32, event: i32, sensor: i32, threshold: u32) -> i32;
        fn mn_notify(slot: i32);
        fn usleep(us: u32) -> i32;
    }

    fn read(buf: &mut [u8], control: i32) -> &[u8] {
        // SAFETY: synchronous read into a live, bounded slice.
        let n = unsafe { mn_read(buf.as_mut_ptr(), buf.len(), control) };
        buf.get(..n as usize).unwrap_or_default()
    }

    fn sample() -> Option<(u32, u32)> {
        let (total, used) = memory(read(&mut [0; 1024], -1))?;
        // SAFETY: scalar samples, the adapter owns both endpoints.
        (unsafe { mn_publish(total, used) } == 1).then_some((total, used))
    }

    #[unsafe(no_mangle)]
    extern "C" fn mn_start() -> i32 {
        sample().is_some() as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn mn_worker(_: *mut core::ffi::c_void) -> *mut core::ffi::c_void {
        let mut watches = [Watch::default(), Watch::default()];
        loop {
            // SAFETY: this worker and its descriptors live in the single Qt
            // booster child until that child exits.
            unsafe { usleep(500_000) };
            let Some((total, used)) = sample() else {
                continue;
            };
            for (slot, watch) in watches.iter_mut().enumerate() {
                let slot = slot as i32;
                if let Some((event, sensor, limit)) = registration(read(&mut [0; 96], slot), total)
                {
                    // SAFETY: the binding checks both descriptor identities.
                    if unsafe { mn_register(slot, event, sensor, limit) } == 1 {
                        *watch = Watch {
                            threshold: limit,
                            low: false,
                        };
                    }
                }
                if watch.update(used) {
                    // SAFETY: mn_register retained a private eventfd duplicate.
                    unsafe { mn_notify(slot) };
                }
            }
        }
    }
}

#[test]
fn real_available_memory_and_reclaimable_cache() {
    assert_eq!(mn_kib(1_932_360, 4096), 7_729_440);
    assert_eq!(mn_kib(1024, 1), 1);
    assert_eq!(mn_kib(u32::MAX, 4096), i32::MAX as u32);
    assert_eq!(
        memory(b"MemTotal:  7873024 kB\nMemFree: 80 kB\nMemAvailable:  6222200 kB\n"),
        Some((7873024, 1650824))
    );
    for bad in [
        b"MemTotal: 1234 kB\n".as_slice(),
        b"MemTotal: 100 kB\nMemAvailable: 101 kB\n",
        b"MemTotal: 100 mB\nMemAvailable: 90 kB\n",
        b"MemTotal: 4294967296 kB\nMemAvailable: 2 kB\n",
    ] {
        assert_eq!(memory(bad), None);
    }
}

#[test]
fn retail_subscription_signals_both_edges_once() {
    assert_eq!(registration(b"9 11 850", 1000), Some((9, 11, 850)));
    assert_eq!(
        registration(b"23 22 656999023 22 6569990", 7_729_440),
        Some((23, 22, 6_569_990))
    );
    for bad in [
        b"".as_slice(),
        b"23 22 656999023 22 6569991",
        b"23 22 656999023 22 65699",
        b"9 9 850",
        b"0 4 850",
        b"5 6 0",
        b"9 11 1001",
        b"5 6 850 1",
    ] {
        assert_eq!(registration(bad, 1000), None);
    }
    let mut watch = Watch::default();
    assert!(!watch.update(900));
    watch.threshold = 850;
    assert_eq!(
        [843, 850, 860, 850, 849, 840].map(|u| watch.update(u)),
        [false, true, false, false, true, false]
    );
}

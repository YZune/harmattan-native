// SPDX-License-Identifier: GPL-2.0-or-later
//! Read-only status path for CSD's SIM1 driver on the paired online panel.
//! There is one SIM1 instance. Its route, callbacks and status reads all run
//! on the CSD GLib context. Only a confirmed primary UIM sample can raise it.
#![cfg_attr(not(test), no_std)]

const OK: u32 = 1; // libcsd-sim1 GetSIMStatus and base_init, not Qt's Status enum
const UNKNOWN: u32 = 0;

fn binding(path: &[u8], mode: i32) -> i32 {
    const NOW: i32 = 2;
    const DEEPBIND: i32 = 8;
    if path == b"/usr/lib/csd/plugins/libcsd-sim1.so" && mode == NOW | DEEPBIND {
        NOW
    } else {
        mode
    }
}

// Snapshot at 120 s, final NAS sample at 200 s, withdrawal at 220 s.
// Don't keep a sample if the hardware loop stopped before withdrawing it.
const VALID_MS: i64 = 100_000;

fn fresh(data: &[u8], now: i64) -> bool {
    let Ok(bytes) = data.try_into() else {
        return false;
    };
    let time = i64::from_le_bytes(bytes);
    time > 0 && now >= time && now - time < VALID_MS
}

#[derive(Default)]
struct Route {
    up: bool,
}

impl Route {
    fn change(&mut self, current: bool) -> Option<u32> {
        if self.up == current {
            return None;
        }
        self.up = current;
        Some(if current { 2 } else { 1 }) // cmt_route_status up / down
    }
}

mod arm {
    use super::*;
    use core::ffi::{c_int, c_void};

    type Notify = unsafe extern "C" fn(*mut c_void, u32);
    type Link = unsafe extern "C" fn(u32, *mut c_void);

    // ARM EABI callback table written by the original five *_init functions.
    // Only the status slot is consumed. No identity, PIN or write operations
    // are admitted by the system bus policy on this image.
    #[repr(C)]
    struct Callbacks {
        before: [usize; 30],
        status: Option<Notify>,
        after: [usize; 4],
    }
    #[cfg(not(test))]
    const _: () = assert!(core::mem::offset_of!(Callbacks, status) == 0x78);
    static mut CALLBACKS: Callbacks = Callbacks {
        before: [0; 30],
        status: None,
        after: [0; 4],
    };
    static mut ROUTE: Route = Route { up: false };
    static mut LINK: Option<Link> = None;
    static mut TIMER: u32 = 0;
    static mut SUBSCRIPTION: *mut c_void = core::ptr::null_mut();
    static mut STARTED: bool = false;

    #[cfg(not(test))]
    unsafe extern "C" {
        fn uim_sample(data: *mut u8, size: usize, now: *mut i64) -> isize;
        fn g_timeout_add(
            ms: u32,
            cb: extern "C" fn(*mut c_void) -> c_int,
            data: *mut c_void,
        ) -> u32;
        fn g_source_remove(id: u32) -> c_int;
        fn abort() -> !;
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn uim_binding(path: *const core::ffi::c_char, mode: c_int) -> c_int {
        if path.is_null() {
            return mode;
        }
        // SAFETY: borrowed dlopen path, only during the call.
        binding(unsafe { core::ffi::CStr::from_ptr(path) }.to_bytes(), mode)
    }

    fn sample() -> bool {
        let mut now = 0;
        let mut bytes = [0; 9];
        // SAFETY: synchronous bounded read, no pointers retained.
        let n = unsafe { uim_sample(bytes.as_mut_ptr(), bytes.len(), &mut now) };
        bytes.get(..n as usize).is_some_and(|b| fresh(b, now))
    }

    fn client() -> *mut c_void {
        (&raw mut CALLBACKS).cast()
    }

    extern "C" fn poll(_: *mut c_void) -> c_int {
        // SAFETY: only on the CSD event loop. End the Rust borrow before
        // calling into the plugin, which in turn enters the SIM driver.
        unsafe {
            if let Some(event) = (&mut *(&raw mut ROUTE)).change(sample()) {
                if let Some(link) = LINK {
                    link(event, core::ptr::null_mut());
                }
                if event == 2 && STARTED {
                    if let Some(notify) = CALLBACKS.status {
                        notify(client(), OK);
                    }
                }
            }
        }
        1
    }

    // SAFETY for the following entry points: calls are serialized by CSD.
    // Only its SIM1 subscription supplies this callback and opaque client.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn uim_watch(handle: *mut c_void, link: Link) {
        unsafe {
            if !handle.is_null() && TIMER == 0 {
                LINK = Some(link);
                SUBSCRIPTION = handle;
                TIMER = g_timeout_add(250, poll, core::ptr::null_mut());
            }
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn uim_unwatch(handle: *mut c_void) {
        unsafe {
            if handle == SUBSCRIPTION && TIMER != 0 {
                g_source_remove(TIMER);
                TIMER = 0;
                LINK = None;
                SUBSCRIPTION = core::ptr::null_mut();
                ROUTE.up = false;
                STARTED = false;
            }
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn isi_sim_init(out: *mut *mut c_void, _: *mut c_void) -> c_int {
        unsafe {
            if out.is_null() || !ROUTE.up || STARTED {
                return 0;
            }
            CALLBACKS.status = None;
            *out = client();
        }
        1
    }

    #[unsafe(no_mangle)]
    extern "C" fn isi_sim_get_callbacks(ctx: *mut c_void) -> *mut c_void {
        if ctx == client() {
            ctx
        } else {
            core::ptr::null_mut()
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn isi_sim_start(ctx: *mut c_void) {
        unsafe { STARTED = ctx == client() && ROUTE.up }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn isi_sim_stop(_: *mut c_void) {
        unsafe { STARTED = false }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn isi_sim_cleanup(ctx: *mut c_void) {
        unsafe { isi_sim_stop(ctx) }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn sim_get_status(ctx: *mut c_void) -> u32 {
        if ctx == client() && unsafe { STARTED && ROUTE.up } && sample() {
            OK
        } else {
            UNKNOWN
        }
    }

    #[cfg(test)]
    use fixtures::{g_source_remove, g_timeout_add, uim_sample};

    #[cfg(test)]
    mod fixtures {
        use super::*;
        use core::ptr::null_mut;
        use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::Relaxed};

        static AVAILABLE: AtomicBool = AtomicBool::new(false);
        static CHANGES: AtomicU32 = AtomicU32::new(0);
        static REMOVED: AtomicU32 = AtomicU32::new(0);

        pub(super) unsafe fn g_timeout_add(
            _: u32,
            _: extern "C" fn(*mut c_void) -> c_int,
            _: *mut c_void,
        ) -> u32 {
            47
        }

        pub(super) unsafe fn g_source_remove(id: u32) -> c_int {
            REMOVED.store(id, Relaxed);
            1
        }

        pub(super) unsafe fn uim_sample(data: *mut u8, size: usize, now: *mut i64) -> isize {
            if size < 8 || !AVAILABLE.load(Relaxed) {
                return -1;
            }
            unsafe {
                data.copy_from_nonoverlapping(120_000i64.to_le_bytes().as_ptr(), 8);
                *now = 200_000;
            }
            8
        }

        unsafe extern "C" fn changed(_: *mut c_void, state: u32) {
            CHANGES.fetch_add(state, Relaxed);
        }

        unsafe extern "C" fn connect(event: u32, _: *mut c_void) {
            let mut ctx = null_mut();
            unsafe {
                if event == 2 && isi_sim_init(&mut ctx, null_mut()) == 1 {
                    let table = isi_sim_get_callbacks(ctx).cast::<Callbacks>();
                    (*table).status = Some(changed);
                    isi_sim_start(ctx);
                } else if event == 1 {
                    isi_sim_stop(client());
                }
            }
        }

        #[test]
        fn plugin_reentry_and_sample_withdrawal() {
            let subscription = core::ptr::dangling_mut::<u8>().cast();
            unsafe {
                uim_watch(subscription, connect);
                poll(null_mut());
                assert_eq!(sim_get_status(client()), UNKNOWN);
                AVAILABLE.store(true, Relaxed);
                poll(null_mut());
                poll(null_mut());
                assert_eq!(CHANGES.load(Relaxed), 1);
                assert_eq!(sim_get_status(client()), OK);
                assert_eq!(sim_get_status(null_mut()), UNKNOWN);
                AVAILABLE.store(false, Relaxed);
                assert_eq!(sim_get_status(client()), UNKNOWN);
                poll(null_mut());
                assert!(!STARTED);
                uim_unwatch(null_mut());
                assert_eq!(REMOVED.load(Relaxed), 0);
                uim_unwatch(subscription);
                assert_eq!(REMOVED.load(Relaxed), 47);
            }
        }
    }

    #[cfg(not(test))]
    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
        unsafe { abort() }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_the_sim_driver_uses_normal_binding() {
        let sim = b"/usr/lib/csd/plugins/libcsd-sim1.so";
        assert_eq!(binding(sim, 10), 2);
        assert_eq!(binding(sim, 2), 2);
        assert_eq!(binding(sim, 11), 11);
        assert_eq!(binding(b"/usr/lib/csd/plugins/libcsd-csnet.so", 10), 10);
        assert_eq!(binding(b"/tmp/libcsd-sim1.so", 10), 10);
    }

    #[test]
    fn exact_monotonic_sample_only() {
        let t = 120_000i64;
        let data = t.to_le_bytes();
        for now in [t, t + VALID_MS - 1] {
            assert!(fresh(&data, now));
        }
        for now in [-1, t - 1, t + VALID_MS, i64::MAX] {
            assert!(!fresh(&data, now));
        }
        for bytes in [&data[..7], &[0; 8], &[0; 9], &(-1i64).to_le_bytes()] {
            assert!(!fresh(bytes, t));
        }
    }
    #[test]
    fn emit_only_on_transitions() {
        let mut route = Route::default();
        assert_eq!(
            [false, true, true, false, false].map(|state| route.change(state)),
            [None, Some(2), None, Some(1), None]
        );
    }
}

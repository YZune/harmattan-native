// SPDX-License-Identifier: GPL-2.0-or-later
//! Live DMS, UIM and NAS samples for retail CSD and SSC.
//! There is one SIM1 instance. Its route, callbacks and status reads all run
//! on the CSD GLib context. Only a confirmed primary UIM sample can raise it.
#![cfg_attr(not(test), no_std)]

#[cfg(any(test, daily))]
#[path = "../cellular/identity.rs"]
mod identity;

const OK: u32 = 1; // libcsd-sim1 GetSIMStatus and base_init, not Qt's Status enum
const UNKNOWN: u32 = 0;
// SIM1's GetSIMStatus dispatch table maps 5/6 to PINRequired/PUKRequired.
// SSC uses a separate table with PinRequired (4) and Blocked (2).
const PIN_REQUIRED: u32 = 5;
const PUK_REQUIRED: u32 = 6;

fn binding(path: &[u8], mode: i32) -> i32 {
    const NOW: i32 = 2;
    const DEEPBIND: i32 = 8;
    if matches!(
        path,
        b"/usr/lib/csd/plugins/libcsd-sim1.so" | b"/usr/lib/csd/plugins/libcsd-csnet.so"
    ) && mode == NOW | DEEPBIND
    {
        NOW
    } else {
        mode
    }
}

// Ten-second refresh, five-second transaction timeout, one second to
// deliver the change. Never reuse a previous registration after expiry.
const VALID_MS: i64 = 16_000;
const INTERVAL_MS: u32 = 250;
#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
struct Sample {
    mode: u8,
    sim: u32,
    registration: u8,
    bars: u8,
    rssi: i8,
}

fn decode(data: &[u8], now: i64) -> Option<Sample> {
    let &[a, b, c, d, e, f, g, h, mode, sim, registration, bars, rssi] = data else {
        return None;
    };
    let time = i64::from_le_bytes([a, b, c, d, e, f, g, h]);
    if time <= 0
        || now < time
        || now - time >= VALID_MS
        || mode > 2
        || sim > 3
        || registration > 5
        || bars > 5
        || (bars == 0 && rssi != 0)
        || (bars > 0 && (!matches!(registration, 1 | 2) || !(-125..=-20).contains(&(rssi as i8))))
        || (registration != 0 && (mode != 2 || sim != 1))
    {
        return None;
    }
    Some(Sample {
        mode,
        sim: match sim {
            1 => OK,
            2 => PIN_REQUIRED,
            3 => PUK_REQUIRED,
            _ => UNKNOWN,
        },
        registration,
        bars,
        rssi: rssi as i8,
    })
}

impl Sample {
    // PR1.3 SSC publication ABI, in order PowerState, ModemState,
    // SimState, NetState, ServiceState. Do not report a Phonet link.
    fn ssc(self) -> [u32; 5] {
        let (network, service) = match self.registration {
            _ if self.mode == 1 => (1, 1), // RF off, no service
            1 | 2 => (3, 3),               // Registered, Normal
            3 => (2, 0),                   // Pending
            4 => (7, 1),                   // Rejected
            5 => (5, 1),                   // NoSelected
            _ => (0, 0),
        };
        [
            if self.mode == 0 { 0 } else { 3 },
            match self.mode {
                2 => 14,
                1 => 12,
                _ => 0,
            },
            match self.sim {
                OK => 7,
                PIN_REQUIRED => 4,
                PUK_REQUIRED => 2,
                _ => 0,
            },
            network,
            service,
        ]
    }

    // ISI_CSNET_SIG_REG_STATUS and the CSNet service status enum.
    fn csnet(self) -> (u32, i32) {
        match self.registration {
            _ if self.mode == 1 => (10, 2),
            1 => (0, 0),  // Home, FullService
            2 => (1, 0),  // Roaming
            3 => (4, 2),  // Searching
            4 => (11, 2), // Rejected
            5 => (10, 2), // NoCoverage
            _ => (2, -1), // Unknown
        }
    }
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
    // The daily ICD matches its volatile IAP using the SIM1 identity slot.
    // No subscriber identifier or card data is queried from the modem.
    #[repr(C)]
    struct Callbacks {
        before: [usize; 7],
        imsi: Option<unsafe extern "C" fn(*mut c_void, u32, *const core::ffi::c_char, *mut c_void)>,
        middle: [usize; 22],
        status: Option<Notify>,
        after: [usize; 4],
    }
    #[cfg(not(test))]
    const _: () = {
        assert!(core::mem::offset_of!(Callbacks, imsi) == 0x1c);
        assert!(core::mem::offset_of!(Callbacks, status) == 0x78);
    };
    static mut CALLBACKS: Callbacks = Callbacks {
        before: [0; 7],
        imsi: None,
        middle: [0; 22],
        status: None,
        after: [0; 4],
    };
    static mut ROUTE: Route = Route { up: false };
    static mut LINK: Option<Link> = None;
    static mut LAST: Option<Sample> = None;
    static mut TIMER: u32 = 0;
    static mut SUBSCRIPTION: *mut c_void = core::ptr::null_mut();
    static mut STARTED: bool = false;
    // A new CSNet subscriber resets LAST independently of the SIM1 route.
    static mut LAST_SIM: u32 = UNKNOWN;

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
        fn csnet_report(
            registration: u32,
            service: i32,
            percent: i32,
            dbm: i32,
            changed: u32,
            first: u32,
        ) -> c_int;
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn uim_binding(path: *const core::ffi::c_char, mode: c_int) -> c_int {
        if path.is_null() {
            return mode;
        }
        // SAFETY: borrowed dlopen path, only during the call.
        binding(unsafe { core::ffi::CStr::from_ptr(path) }.to_bytes(), mode)
    }

    fn sample() -> Sample {
        let mut now = 0;
        let mut bytes = [0; 14];
        // SAFETY: synchronous bounded read, no pointers retained.
        let n = unsafe { uim_sample(bytes.as_mut_ptr(), bytes.len(), &mut now) };
        bytes
            .get(..n as usize)
            .and_then(|b| decode(b, now))
            .unwrap_or_default()
    }

    // Only the separate sscd binding calls this on its ISI main thread.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn ssc_sample(output: *mut u32, timeout: c_int) -> c_int {
        let fields = sample().ssc();
        // SAFETY: ARM shim supplies a writable array of five words.
        unsafe {
            output.copy_from_nonoverlapping(fields.as_ptr(), fields.len());
        }
        if timeout < 0 {
            INTERVAL_MS as c_int
        } else {
            timeout.min(INTERVAL_MS as c_int)
        }
    }

    fn client() -> *mut c_void {
        (&raw mut CALLBACKS).cast()
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn csnet_attached() {
        // SAFETY: CSD serializes client attachment and polling on its GLib loop.
        unsafe { LAST = None };
    }

    extern "C" fn poll(_: *mut c_void) -> c_int {
        // SAFETY: only on the CSD event loop. End the Rust borrow before
        // calling into the plugin, which in turn enters the SIM driver.
        unsafe {
            let value = sample();
            let net = value.csnet();
            // PR1.3 derives its bars by rounding up in 20% steps.
            // Keep registration notifications independent of RSSI noise.
            // Initialize the local transport once per attached client.
            // Without access defaults and CLIENT_READY, DataTechnology
            // stays null or CellNameDisplayEnabled stays -1. Either makes
            // CSD retry a GetAll call indefinitely.
            let previous = LAST;
            let changed = u32::from(previous.map(|s| s.csnet()) != Some(net));
            if previous != Some(value)
                && csnet_report(
                    net.0,
                    net.1,
                    i32::from(value.bars) * 20,
                    i32::from(value.rssi),
                    changed,
                    u32::from(previous.is_none()),
                ) != 0
            {
                LAST = Some(value);
            }
            let route = (&mut *(&raw mut ROUTE)).change(value.sim != UNKNOWN);
            if let (Some(event), Some(link)) = (route, LINK) {
                link(event, core::ptr::null_mut());
            }
            let previous_sim = LAST_SIM;
            LAST_SIM = value.sim;
            if value.sim != UNKNOWN
                && STARTED
                && (route == Some(2) || previous_sim != value.sim)
                && let Some(notify) = CALLBACKS.status
            {
                notify(client(), value.sim);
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
                TIMER = g_timeout_add(INTERVAL_MS, poll, core::ptr::null_mut());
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
                LAST = None;
                LAST_SIM = UNKNOWN;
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
            CALLBACKS.imsi = None;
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
        if ctx == client() && unsafe { STARTED && ROUTE.up } {
            sample().sim
        } else {
            UNKNOWN
        }
    }

    #[cfg(any(test, daily))]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn sim_query_imsi(ctx: *mut c_void, request: *mut c_void) -> c_int {
        // libsim dispatches (client, result, text, transaction) to the
        // callback installed by SIM1 identity_init. Complete on its GLib
        // thread, just like the plugin's cached reply. Never retain pointers.
        if request.is_null() || unsafe { sim_get_status(ctx) } != OK {
            return -1;
        }
        let Some(reply) = (unsafe { CALLBACKS.imsi }) else {
            return -1;
        };
        unsafe { reply(ctx, 0, identity::CARD.as_ptr(), request) };
        0
    }

    #[cfg(daily)]
    #[unsafe(no_mangle)]
    extern "C" fn sim_query_iccid(_: *mut c_void, _: *mut c_void) -> c_int {
        // No ICCID service. Return the libsim request-unavailable result.
        -1
    }

    #[cfg(test)]
    use fixtures::{csnet_report, g_source_remove, g_timeout_add, uim_sample};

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

        static RESETS: AtomicU32 = AtomicU32::new(0);

        pub(super) unsafe fn csnet_report(
            _: u32,
            _: i32,
            _: i32,
            _: i32,
            changed: u32,
            first: u32,
        ) -> i32 {
            assert!(first <= changed);
            RESETS.fetch_add(first, Relaxed);
            1
        }

        pub(super) unsafe fn uim_sample(data: *mut u8, size: usize, now: *mut i64) -> isize {
            if size < 13 || !AVAILABLE.load(Relaxed) {
                return -1;
            }
            unsafe {
                data.copy_from_nonoverlapping(120_000i64.to_le_bytes().as_ptr(), 8);
                data.add(8)
                    .copy_from_nonoverlapping([2, 1, 1, 4, 180].as_ptr(), 5);
                *now = 121_000;
            }
            13
        }

        unsafe extern "C" fn changed(_: *mut c_void, state: u32) {
            CHANGES.fetch_add(state, Relaxed);
        }

        static REPLIES: AtomicU32 = AtomicU32::new(0);

        unsafe extern "C" fn identity(
            ctx: *mut c_void,
            result: u32,
            text: *const core::ffi::c_char,
            request: *mut c_void,
        ) {
            assert_eq!(ctx, client());
            assert_eq!(result, 0);
            assert_eq!(unsafe { core::ffi::CStr::from_ptr(text) }, c"cmnet-ram");
            assert_eq!(request, core::ptr::dangling_mut::<u8>().cast());
            REPLIES.fetch_add(1, Relaxed);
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
                assert_eq!(RESETS.load(Relaxed), 1);
                csnet_attached();
                poll(null_mut());
                poll(null_mut());
                assert_eq!(RESETS.load(Relaxed), 2);
                assert_eq!(CHANGES.load(Relaxed), 1);
                assert_eq!(sim_get_status(client()), OK);
                assert_eq!(sim_get_status(null_mut()), UNKNOWN);
                assert_eq!(sim_query_imsi(client(), subscription), -1);
                let table = isi_sim_get_callbacks(client()).cast::<Callbacks>();
                (*table).imsi = Some(identity);
                assert_eq!(sim_query_imsi(client(), null_mut()), -1);
                assert_eq!(sim_query_imsi(null_mut(), subscription), -1);
                assert_eq!(sim_query_imsi(client(), subscription), 0);
                AVAILABLE.store(false, Relaxed);
                assert_eq!(sim_query_imsi(client(), subscription), -1);
                assert_eq!(REPLIES.load(Relaxed), 1);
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
    fn only_the_two_retail_cellular_plugins_use_normal_binding() {
        let sim = b"/usr/lib/csd/plugins/libcsd-sim1.so";
        assert_eq!(binding(sim, 10), 2);
        assert_eq!(binding(sim, 2), 2);
        assert_eq!(binding(sim, 11), 11);
        assert_eq!(binding(b"/usr/lib/csd/plugins/libcsd-csnet.so", 10), 2);
        assert_eq!(binding(b"/tmp/libcsd-sim1.so", 10), 10);
    }

    #[test]
    fn exact_monotonic_sample_only() {
        let t = 120_000i64;
        let mut data = [0; 13];
        data[..8].copy_from_slice(&t.to_le_bytes());
        data[8..].copy_from_slice(&[2, 1, 1, 4, 180]);
        for now in [t, t + VALID_MS - 1] {
            let current = decode(&data, now).unwrap();
            assert_eq!(current.ssc(), [3, 14, 7, 3, 3]);
            assert_eq!(current.csnet(), (0, 0));
        }
        for now in [-1, t - 1, t + VALID_MS, i64::MAX] {
            assert_eq!(decode(&data, now), None);
        }
        for bytes in [&data[..10], &[0; 11], &[0; 12], &[0; 14]] {
            assert_eq!(decode(bytes, t), None);
        }
        for sample in [
            [2, 1, 1, 6, 180],
            [2, 1, 3, 4, 180],
            [1, 1, 0, 0, 180],
            [2, 1, 1, 4, 0],
        ] {
            data[8..].copy_from_slice(&sample);
            assert!(decode(&data, t).is_none());
        }
        data[8..].copy_from_slice(&[1, 1, 0, 0, 0]);
        assert_eq!(decode(&data, t).unwrap().ssc(), [3, 12, 7, 1, 1]);
        for bad in [
            [0, 1, 1],
            [2, 0, 1],
            [2, 1, 6],
            [3, 0, 0],
            [2, 4, 0],
            [2, 2, 1],
            [2, 3, 1],
        ] {
            data[8..11].copy_from_slice(&bad);
            assert_eq!(decode(&data, t), None);
        }
        for (wire, sim, ssc) in [(2, PIN_REQUIRED, 4), (3, PUK_REQUIRED, 2)] {
            data[8..].copy_from_slice(&[1, wire, 0, 0, 0]);
            let value = decode(&data, t).unwrap();
            assert_eq!(value.sim, sim);
            assert_eq!(value.ssc(), [3, 12, ssc, 1, 1]);
            assert_eq!(value.csnet(), (10, 2));
        }
        for (reg, net, csnet) in [
            (0, 0, 2),
            (1, 3, 0),
            (2, 3, 1),
            (3, 2, 4),
            (4, 7, 11),
            (5, 5, 10),
        ] {
            data[8..11].copy_from_slice(&[2, 1, reg]);
            let s = decode(&data, t).unwrap();
            assert_eq!(s.ssc()[3], net);
            assert_eq!(s.csnet().0, csnet);
        }
        assert_eq!(Sample::default().ssc(), [0; 5]);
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

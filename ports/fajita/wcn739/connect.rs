// SPDX-License-Identifier: GPL-2.0-or-later
//! An ARMv7 client of the original libconnsettings and libconic.
//! Only an explicit WLAN_INFRA IAP is requested. No network selection,
//! radio commands, authentication or packet handling happen in this client.
#![cfg_attr(not(test), no_std)]

mod interface;

const SIZE: usize = 106;
const MAGIC: &[u8] = b"W739IAP1";

fn fields(data: &[u8; SIZE]) -> Option<(&[u8], &core::ffi::CStr)> {
    let n = usize::from(data[8]);
    let m = usize::from(data[9]);
    if &data[..8] != MAGIC || !(1..=32).contains(&n) || !(8..=63).contains(&m) {
        return None;
    }
    let ssid = &data[10..10 + n];
    let phrase = &data[42..42 + m];
    if !ssid.iter().chain(phrase).all(|c| (32..=126).contains(c))
        || data[10 + n..42]
            .iter()
            .chain(&data[42 + m..])
            .any(|&c| c != 0)
    {
        return None;
    }
    Some((
        ssid,
        core::ffi::CStr::from_bytes_with_nul(&data[42..=42 + m]).ok()?,
    ))
}

// The original applet and status menu display the IAP name. The
// transport accepts printable ASCII only, including a full 32-byte SSID.
#[cfg(any(settings, test))]
fn display_name(ssid: &[u8]) -> [u8; 33] {
    let mut name = [0; 33];
    name[..ssid.len()].copy_from_slice(ssid);
    name
}

// Once the user takes control, ICD owns any subsequent connection.
// A missing or different SSID must never be credited to the boot IAP.
#[cfg(any(settings, test))]
#[derive(Default)]
struct Selection {
    initial: bool,
    left: bool,
    matching: bool,
}

#[cfg(any(settings, test))]
impl Selection {
    fn event(&mut self, phase: i32, boot_iap: bool, controlled: bool) -> Option<u8> {
        if !self.initial {
            if phase == 0 && boot_iap {
                self.initial = true;
                self.matching = true;
            }
            return None;
        }
        if !controlled {
            return None;
        }
        match phase {
            1 | 2 if !self.left => {
                self.left = true;
                self.matching = false;
                Some(b'D')
            }
            0..=3 if self.left => Some(0),
            _ => None,
        }
    }

    fn sample(&mut self, observed: Option<u8>) -> Option<u8> {
        if !self.left || self.matching == observed.is_some() {
            return None;
        }
        self.matching = observed.is_some();
        Some(match observed {
            Some(b'2') => b'L',
            Some(b'5') => b'H',
            _ => b'D',
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_follow_a_user_handoff_after_the_original_connection() {
        let mut state = Selection::default();
        assert_eq!(state.event(2, true, true), None);
        assert_eq!(state.event(0, false, true), None);
        assert_eq!(state.event(3, true, false), None);
        assert_eq!(state.event(0, true, false), None);
        assert_eq!(state.event(2, true, false), None);
        assert_eq!(state.sample(None), None);
        assert_eq!(state.event(1, true, true), Some(b'D'));
        assert_eq!(state.event(2, true, true), Some(0));
        assert_eq!(state.event(0, false, true), Some(0));
        assert_eq!(state.sample(None), None);
        assert_eq!(state.sample(Some(b'5')), Some(b'H'));
        assert_eq!(state.sample(Some(b'5')), None);
        assert_eq!(state.sample(None), Some(b'D'));
        assert_eq!(state.sample(Some(b'2')), Some(b'L'));
    }

    #[test]
    fn framed_iap() {
        let mut data = [0; SIZE];
        data[..8].copy_from_slice(MAGIC);
        data[8] = 32;
        data[9] = 63;
        data[10..105].fill(b'x');
        let name = display_name(fields(&data).unwrap().0);
        assert_eq!(&name[..32], &[b'x'; 32]);
        assert_eq!(name[32], 0);
        assert_eq!(&display_name(b"a b")[..4], b"a b\0");
        for (offset, invalid) in [
            (0, 0),
            (8, 0),
            (8, 33),
            (9, 7),
            (9, 64),
            (10, 0),
            (42, 10),
            (105, 1),
        ] {
            let mut changed = data;
            changed[offset] = invalid;
            assert!(fields(&changed).is_none());
        }
        data[8] = 31;
        assert!(fields(&data).is_none());
    }
}

#[cfg(not(test))]
mod client {
    use super::{SIZE, fields};
    use core::{
        ffi::{CStr, c_char, c_void},
        ptr,
    };

    type Handle = *mut c_void;
    type Text = *const c_char;
    const IAP: &CStr = c"fajita-ram-wlan";
    const CONNECTION: i32 = 3;

    // PR1.3 uses an ARM32 GLib main context and the system D-Bus for ICD.
    unsafe extern "C" {
        fn getuid() -> u32;
        #[cfg(settings)]
        fn access(path: Text, mode: i32) -> i32;
        fn read(fd: i32, p: *mut u8, size: usize) -> isize;
        fn write(fd: i32, p: *const u8, size: usize) -> isize;
        fn _exit(status: i32) -> !;
        fn g_type_init();
        fn dbus_bus_get(bus: i32, error: Handle) -> Handle;
        fn dbus_connection_setup_with_g_main(bus: Handle, ctx: Handle);
        fn g_main_loop_new(ctx: Handle, run: i32) -> Handle;
        fn g_main_loop_run(ctx: Handle);
        fn g_timeout_add(
            interval: u32,
            callback: extern "C" fn(Handle) -> i32,
            data: Handle,
        ) -> u32;
        fn g_signal_connect_data(
            obj: Handle,
            name: Text,
            cb: extern "C" fn(Handle, Handle, Handle),
            data: Handle,
            destroy: Handle,
            flags: u32,
        ) -> usize;
        fn conn_settings_open(kind: i32, name: Text) -> Handle;
        fn conn_settings_close(config: Handle);
        fn conn_settings_set_string(config: Handle, key: Text, value: Text) -> i32;
        fn conn_settings_set_bool(config: Handle, key: Text, value: i32) -> i32;
        fn conn_settings_set_byte_array(config: Handle, key: Text, bytes: *const u8, n: u32)
        -> i32;
        fn con_ic_connection_new() -> Handle;
        fn con_ic_connection_connect_by_id(obj: Handle, iap: Text, flags: u32) -> i32;
        fn con_ic_connection_event_get_status(event: Handle) -> i32;
        fn con_ic_connection_event_get_error(event: Handle) -> i32;
        fn con_ic_event_get_iap_id(event: Handle) -> Text;
    }

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo) -> ! {
        unsafe { _exit(87) }
    }

    fn status(code: u8) {
        if unsafe { write(3, &code, 1) } != 1 {
            unsafe { _exit(86) }
        }
    }

    struct Target {
        name: [u8; 32],
        len: usize,
        #[cfg(settings)]
        selection: core::cell::RefCell<super::Selection>,
    }

    #[cfg(settings)]
    extern "C" fn observe(data: Handle) -> i32 {
        // GLib serializes this with the libconic callback. Read only the
        // selected interface. Never scan, issue a second request or retry.
        let target = unsafe { &*data.cast::<Target>() };
        let mut selection = target.selection.borrow_mut();
        if selection.left {
            let current = super::interface::current(&target.name[..target.len]);
            if let Some(code) = selection.sample(current) {
                status(code);
            }
        }
        1
    }

    extern "C" fn identify(data: Handle) -> i32 {
        // The caller retains the target for the lifetime of the GLib loop.
        let target = unsafe { &*data.cast::<Target>() };
        #[cfg(settings)]
        {
            let selection = target.selection.borrow();
            if selection.left && !selection.matching {
                return 0;
            }
        }
        status(super::interface::current(&target.name[..target.len]).unwrap_or(b'M'));
        0
    }

    #[cfg(repeat_target)]
    extern "C" fn repeat(target: Handle) -> i32 {
        identify(target);
        1
    }

    extern "C" fn event(_: Handle, value: Handle, target: Handle) {
        if value.is_null() {
            status(b'E');
            return;
        }
        // The event and its IAP string are borrowed for this callback only.
        unsafe {
            let id = con_ic_event_get_iap_id(value);
            let exact = !id.is_null() && CStr::from_ptr(id) == IAP;
            let phase = con_ic_connection_event_get_status(value);
            let error = con_ic_connection_event_get_error(value);
            #[cfg(settings)]
            {
                let session = &*target.cast::<Target>();
                let controlled = access(c"/run/wcn-user".as_ptr(), 0) == 0;
                if let Some(event) =
                    session
                        .selection
                        .borrow_mut()
                        .event(phase, exact && error == 0, controlled)
                {
                    if event != 0 {
                        status(event);
                    }
                    return;
                }
            }
            let code = match (phase, error) {
                (0, 0) if exact => b'C',
                (3, 0) if exact => b'U',
                (_, 1) => b'V',
                (_, 2) => b'F',
                (_, 3) => b'X',
                _ => b'E',
            };
            status(code);
            if code == b'C' {
                identify(target);
                #[cfg(settings)]
                if g_timeout_add(4_000, observe, target) == 0 {
                    status(b'M');
                }
                if g_timeout_add(65_000, identify, target) == 0 {
                    status(b'M');
                }
                #[cfg(repeat_target)]
                if g_timeout_add(120_000, repeat, target) == 0 {
                    status(b'M');
                }
            }
        }
    }

    fn configure(data: &[u8; SIZE]) -> bool {
        let Some((ssid, phrase)) = fields(data) else {
            return false;
        };
        #[cfg(settings)]
        let label = super::display_name(ssid);
        #[cfg(settings)]
        let Ok(name) = CStr::from_bytes_until_nul(&label) else {
            return false;
        };
        #[cfg(not(settings))]
        let name = c"WLAN";
        // The original settings service copies all values synchronously.
        // Publish the type last so an incomplete IAP cannot be selected.
        unsafe {
            let cfg = conn_settings_open(CONNECTION, IAP.as_ptr());
            if cfg.is_null() {
                return false;
            }
            let set =
                |k: &CStr, v: &CStr| conn_settings_set_string(cfg, k.as_ptr(), v.as_ptr()) == 0;
            let ok = set(c"name", name)
                && conn_settings_set_byte_array(
                    cfg,
                    c"wlan_ssid".as_ptr(),
                    ssid.as_ptr(),
                    ssid.len() as u32,
                ) == 0
                && set(c"wlan_security", c"WPA_PSK")
                && set(c"EAP_wpa_preshared_passphrase", phrase)
                && set(c"ipv4_type", c"AUTO")
                && conn_settings_set_bool(cfg, c"ipv4_autodns".as_ptr(), 1) == 0
                && set(c"type", c"WLAN_INFRA");
            conn_settings_close(cfg);
            ok
        }
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn main() -> i32 {
        let mut data = [0; SIZE];
        let null = ptr::null_mut();
        // PID 1 writes exactly one frame in a single pipe write before exec.
        if unsafe { getuid() != 1000 || read(0, data.as_mut_ptr(), SIZE) != SIZE as isize } {
            return 80;
        }
        unsafe { g_type_init() };
        let mut target = Target {
            name: [0; 32],
            len: usize::from(data[8]),
            #[cfg(settings)]
            selection: Default::default(),
        };
        target.name.copy_from_slice(&data[10..42]);
        let ready = configure(&data);
        for byte in &mut data {
            unsafe {
                ptr::write_volatile(byte, 0);
            }
        }
        if !ready {
            return 81;
        }
        status(b'I');
        unsafe {
            let bus = dbus_bus_get(1, null);
            if bus.is_null() {
                return 82;
            }
            dbus_connection_setup_with_g_main(bus, null);
            let main_loop = g_main_loop_new(null, 0);
            let connection = con_ic_connection_new();
            if main_loop.is_null()
                || connection.is_null()
                || g_signal_connect_data(
                    connection,
                    c"connection-event".as_ptr(),
                    event,
                    ptr::from_mut(&mut target).cast(),
                    null,
                    0,
                ) == 0
            {
                return 83;
            }
            if con_ic_connection_connect_by_id(connection, IAP.as_ptr(), 0) == 0 {
                return 84;
            }
            status(b'R');
            g_main_loop_run(main_loop);
        }
        85
    }
}

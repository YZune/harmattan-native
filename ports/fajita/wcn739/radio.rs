// SPDX-License-Identifier: GPL-2.0-or-later
//! Validate PR1.3 radio requests at MCE's system-bus input. Bus policy
//! can match the method, but only the receiver can validate its bit mask.
#![cfg_attr(not(test), no_std)]

#[cfg(any(test, all(mobile, not(daily))))]
fn mobile_request(states: u32, mask: u32) -> bool {
    // GPRS explicitly tests all three bits. On PR1.3 bit 4 also controls
    // Internet access. The mobile driver keeps wlan0 down independently.
    states == 7 && mask == 7
}

#[cfg(any(not(mobile), test))]
const MASTER_WLAN: u32 = 1 | 4;

#[cfg(any(not(mobile), test))]
fn permissible(states: u32, mask: u32) -> bool {
    mask != 0 && mask & !MASTER_WLAN == 0 && states & !MASTER_WLAN == 0
}

// The user can change the master bit without requesting a WLAN start.
#[cfg(any(all(resident, not(daily)), test))]
fn wlan_request(states: u32, mask: u32, contact: bool) -> bool {
    contact
        && permissible(states, mask)
        && mask & states & 4 != 0
        && (mask & 1 == 0 || states & 1 != 0)
}

#[cfg(any(daily, test))]
mod requests;

#[cfg(test)]
#[test]
fn explicit_wlan_switch_only() {
    for states in 0..16 {
        for mask in 0..16 {
            assert_eq!(mobile_request(states, mask), states == 7 && mask == 7);
        }
    }
    for (states, mask, contact, expected) in [
        (4, 4, true, true),
        (5, 5, true, true),
        (4, 5, true, false),
        (1, 1, true, false),
        (0, 4, true, false),
        (4, 4, false, false),
        (7, 7, true, false),
        (4, 6, true, false),
    ] {
        assert_eq!(wlan_request(states, mask, contact), expected);
    }
}

#[cfg(not(test))]
mod input {
    use core::ffi::{c_char, c_void};
    use core::ptr::null_mut;

    type Handle = *mut c_void;
    type Text = *const c_char;
    type Filter = unsafe extern "C" fn(Handle, Handle, Handle) -> i32;

    unsafe extern "C" {
        fn dbus_bus_get(kind: i32, error: Handle) -> Handle;
        fn dbus_connection_add_filter(
            bus: Handle,
            callback: Filter,
            data: Handle,
            free: Handle,
        ) -> i32;
        fn dbus_message_get_type(message: Handle) -> i32;
        fn dbus_message_get_no_reply(message: Handle) -> i32;
        fn dbus_message_new_error(message: Handle, name: Text, text: Text) -> Handle;
        fn dbus_connection_send(bus: Handle, message: Handle, serial: *mut u32) -> i32;
        fn dbus_message_unref(message: Handle);
        fn dbus_message_has_member(message: Handle, name: Text) -> i32;
        fn dbus_message_has_signature(message: Handle, signature: Text) -> i32;
        fn dbus_message_get_args(message: Handle, error: Handle, first: i32, ...) -> i32;
        fn access(path: Text, mode: i32) -> i32;
        #[cfg(resident)]
        fn write(fd: i32, bytes: *const u8, len: usize) -> isize;
        #[cfg(resident)]
        fn fcntl(fd: i32, command: i32, ...) -> i32;
    }

    const UINT32: i32 = b'u' as i32;
    const HANDLED: i32 = 0;
    const CONTINUE: i32 = 1;

    unsafe extern "C" fn receive(bus: Handle, message: Handle, _: Handle) -> i32 {
        // libdbus owns the message throughout this call. Leave other MCE
        // traffic and the original module's radio notifications alone.
        unsafe {
            if dbus_message_get_type(message) != 1
                || dbus_message_has_member(message, c"req_radio_states_change".as_ptr()) == 0
            {
                return CONTINUE;
            }
            let (mut states, mut mask) = (0u32, 0u32);
            // A paired daily session explicitly requests all three at boot.
            // Resident MCE must be able to request the first driver permit.
            #[cfg(all(daily, not(resident)))]
            let local = access(c"/run/host-power-once".as_ptr(), 0) == 0;
            #[cfg(all(mobile, not(daily)))]
            let local = access(c"/run/mobile-online".as_ptr(), 0) == 0;
            #[cfg(not(mobile))]
            let local = access(c"/run/wcn-user".as_ptr(), 0) == 0;
            #[cfg(resident)]
            let contact = access(c"/run/wcn-contact".as_ptr(), 0) == 0
                || access(c"/run/wcn-local".as_ptr(), 0) == 0;
            #[cfg(all(resident, daily))]
            let local = contact;
            #[cfg(all(resident, not(daily)))]
            let local = local || contact;
            if local
                && dbus_message_has_signature(message, c"uu".as_ptr()) != 0
                && dbus_message_get_args(
                    message,
                    null_mut(),
                    UINT32,
                    &raw mut states,
                    UINT32,
                    &raw mut mask,
                    0i32,
                ) != 0
                && {
                    #[cfg(daily)]
                    {
                        // No local grant is implied by another radio being on.
                        let change = super::requests::command(states, mask);
                        #[cfg(resident)]
                        let allowed = change.is_some_and(|cmd| write(73, &cmd, 1) == 1);
                        #[cfg(not(resident))]
                        let allowed = change.is_some();
                        allowed
                    }
                    #[cfg(all(mobile, not(resident), not(daily)))]
                    {
                        super::mobile_request(states, mask)
                    }
                    #[cfg(not(mobile))]
                    {
                        super::permissible(states, mask)
                    }
                }
            {
                #[cfg(all(resident, not(daily)))]
                if access(c"/run/wcn-connected".as_ptr(), 0) != 0 {
                    // PID 1 rechecks the physical contact and owns the only
                    // revocable driver permit. Send no identifiers or secrets.
                    let request = u8::from(super::wlan_request(states, mask, local));
                    if (mask & 4 != 0 || mask & 1 != 0 && states & 1 == 0)
                        && write(73, &request, 1) != 1
                    {
                        return HANDLED;
                    }
                }
                return CONTINUE;
            }
            if dbus_message_get_no_reply(message) == 0 {
                let error = dbus_message_new_error(
                    message,
                    c"org.freedesktop.DBus.Error.AccessDenied".as_ptr(),
                    #[cfg(mobile)]
                    c"Radio state not allowed in this data session".as_ptr(),
                    #[cfg(not(mobile))]
                    c"Only local WLAN changes are available".as_ptr(),
                );
                if !error.is_null() {
                    dbus_connection_send(bus, error, null_mut());
                    dbus_message_unref(error);
                }
            }
        }
        HANDLED
    }

    #[unsafe(no_mangle)]
    extern "C" fn wcn_radio_init() -> i32 {
        // Do not forward MCE's descriptor across a subsequent exec.
        #[cfg(resident)]
        if unsafe { fcntl(73, 2, 1i32) } < 0 {
            return 0;
        }
        // MCE and libradiostates use the same shared system connection.
        // Keep the initial reference for the lifetime of this process.
        unsafe {
            let bus = dbus_bus_get(1, null_mut());
            i32::from(
                !bus.is_null()
                    && dbus_connection_add_filter(bus, receive, null_mut(), null_mut()) != 0,
            )
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn only_master_and_wlan() {
        for mask in 0..=255 {
            for states in 0..=255 {
                assert_eq!(
                    super::permissible(states, mask),
                    matches!(mask, 1 | 4 | 5) && matches!(states, 0 | 1 | 4 | 5)
                );
            }
        }
        assert!(!super::permissible(1, u32::MAX));
        assert!(!super::permissible(1 << 31, 4));
    }
}

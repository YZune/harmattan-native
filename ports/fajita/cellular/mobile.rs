// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 PR1.3 side of the single-context CMNET driver. The private channel
//! is opened only after the paired hardware process verified the primary
//! USIM, non-roaming home PLMN, LTE registration and packet attachment.
use super::*;
use core::{
    ptr,
    sync::atomic::{AtomicBool, Ordering},
};

use crate::timing::{EXTRA_MS, PAGE_WAIT_MS};

const IAP: Text = c"fajita-ram-cmnet";
#[path = "identity.rs"]
mod identity;
use identity::CARD;
const CTX: Text = c"com.nokia.csd.GPRS.Context";
const PATH: Text = c"/com/nokia/csd/gprs/context1";
const INITIAL: State = State {
    card: Card::Ready,
    network: Some(crate::Registration::Home),
    bars: 0,
};
static STOPPING: AtomicBool = AtomicBool::new(false);
static CONNECTED: AtomicBool = AtomicBool::new(false);

unsafe extern "C" {
    fn cellular_events();
    fn dbus_bus_name_has_owner(bus: Ptr, name: Str, error: Ptr) -> i32;
    fn dbus_message_set_no_reply(m: Ptr, no_reply: i32);
    fn dbus_bus_add_match(bus: Ptr, rule: Str, error: Ptr);
    fn dbus_message_get_reply_serial(message: Ptr) -> u32;
    fn dbus_message_is_signal(message: Ptr, interface: Str, name: Str) -> i32;
    fn dbus_connection_add_filter(
        bus: Ptr,
        cb: extern "C" fn(Ptr, Ptr, Ptr) -> i32,
        data: Ptr,
        destroy: Ptr,
    ) -> i32;
    fn getuid() -> u32;
    fn _exit(code: i32) -> !;
    fn fork() -> i32;
    fn execv(file: Str, args: *const Str) -> i32;
    fn execl(file: Str, arg: Str, ...) -> i32;
    fn open(file: Str, flags: i32, ...) -> i32;
    fn close(fd: i32) -> i32;
    fn read(fd: i32, b: *mut u8, n: usize) -> isize;
    fn write(fd: i32, b: *const u8, n: usize) -> isize;
    fn recv(fd: i32, b: *mut u8, n: usize, flags: i32) -> isize;
    fn waitpid(pid: i32, status: *mut i32, flags: i32) -> i32;
    fn kill(pid: i32, sig: i32) -> i32;
    fn g_get_monotonic_time() -> i64;
    fn g_type_init();
    fn g_main_context_iteration(context: Ptr, block: i32) -> i32;
    fn dbus_bus_get(bus: i32, error: Ptr) -> Ptr;
    fn dbus_connection_setup_with_g_main(bus: Ptr, context: Ptr);
    fn g_signal_connect_data(
        obj: Ptr,
        name: Str,
        cb: extern "C" fn(Ptr, Ptr, Ptr),
        data: Ptr,
        destroy: Ptr,
        flags: u32,
    ) -> usize;
    fn conn_settings_open(kind: i32, id: Str) -> Ptr;
    fn conn_settings_set_string(obj: Ptr, key: Str, value: Str) -> i32;
    fn conn_settings_set_bool(obj: Ptr, key: Str, value: i32) -> i32;
    fn conn_settings_close(obj: Ptr);
    fn con_ic_connection_new() -> Ptr;
    fn con_ic_connection_connect_by_id(obj: Ptr, id: Str, flags: u32) -> i32;
    fn con_ic_connection_event_get_status(event: Ptr) -> i32;
    fn con_ic_connection_event_get_error(event: Ptr) -> i32;
    fn con_ic_event_get_iap_id(event: Ptr) -> Str;
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { _exit(88) }
}

fn report(code: u8) {
    if unsafe { write(0, &code, 1) } != 1 {
        unsafe { _exit(89) }
    }
}

// ICD's original hooks duplicate the driver's address, DNS and route writes.
// Check the live kernel result instead of handing root permissions to ICD2.
#[unsafe(no_mangle)]
unsafe extern "C" fn mobile_hook(argc: i32, argv: *const Str) -> i32 {
    if argc < 1 || unsafe { getuid() } != 1000 {
        return 1;
    }
    let arg = |n: usize| unsafe { CStr::from_ptr(*argv.add(n)) };
    if arg(0) == c"/bin/mobile" {
        return -1;
    }
    if argc < 2 || arg(1) != c"rmnet0" {
        return 2;
    }
    if arg(0).to_bytes().ends_with(b"icd-gprs-down.sh") {
        return 0;
    }
    if !arg(0).to_bytes().ends_with(b"icd-gprs-up.sh") || argc < 4 {
        return 3;
    }
    let mut bytes = [0u8; 2048];
    for (name, token) in [
        (c"/proc/net/route", b"rmnet0\t00000000".as_slice()),
        (
            if cfg!(daily) {
                c"/var/run/resolv.conf.rmnet0"
            } else {
                c"/etc/resolv.conf"
            },
            arg(3).to_bytes(),
        ),
    ] {
        let n = unsafe {
            let fd = open(name.as_ptr(), 0);
            let n = read(fd, bytes.as_mut_ptr(), bytes.len());
            close(fd);
            n
        };
        if n <= 0
            || token.is_empty()
            || !bytes[..n as usize].windows(token.len()).any(|s| s == token)
        {
            return 4;
        }
    }
    0
}

fn profile() -> Result<()> {
    // Publish type last. No persistent profile, PIN, credentials or modem NV.
    unsafe {
        let obj = conn_settings_open(3, IAP.as_ptr());
        if obj.is_null() {
            return Err(30);
        }
        let set = |key: Text, v: Text| conn_settings_set_string(obj, key.as_ptr(), v.as_ptr()) == 0;
        let ok = set(c"name", c"China Mobile")
            && set(c"gprs_accesspointname", c"cmnet")
            && conn_settings_set_bool(obj, c"ask_password".as_ptr(), 0) == 0
            && set(c"gprs_username", c"")
            && set(c"gprs_password", c"")
            && set(c"sim_imsi", CARD)
            && set(c"ipv4_type", c"AUTO")
            && conn_settings_set_bool(obj, c"ipv4_autodns".as_ptr(), 1) == 0
            && conn_settings_set_bool(obj, c"autoconnect".as_ptr(), 0) == 0
            && set(c"type", c"GPRS");
        conn_settings_close(obj);
        if !ok {
            return Err(31);
        }
    }
    report(b'P');
    Ok(())
}

extern "C" fn event(_: Ptr, value: Ptr, _: Ptr) {
    unsafe {
        let id = con_ic_event_get_iap_id(value);
        let exact = !id.is_null() && CStr::from_ptr(id) == IAP;
        // The daily ICD2 instance also serves WLAN. Its notifications
        // must not be attributed to the China Mobile IAP.
        if cfg!(daily) && !exact {
            return;
        }
        match (
            con_ic_connection_event_get_status(value),
            con_ic_connection_event_get_error(value),
        ) {
            (0, 0) if exact => {
                if !CONNECTED.swap(true, Ordering::Relaxed) {
                    report(b'C')
                }
            }
            (3, 0) if exact => report(b'U'),
            (2, 0) => {}
            (_, 1) => report(140),
            (_, 2) => report(141),
            (_, 3) => report(142),
            (1, 0) if exact && STOPPING.load(Ordering::Relaxed) => report(b'd'),
            (1, 0) if exact => report(150),
            (0, 0) => report(151),
            (1, 0) => report(152),
            _ => report(143),
        }
    }
}
const ICD: Text = c"com.nokia.icd2";
const ICD_PATH: Text = c"/com/nokia/icd2";

fn method(bus: &Bus, name: Text, path: Text, iface: Text, member: Text, scan: bool) -> Result<u32> {
    let m = Message::owned(unsafe {
        dbus_message_new_method_call(
            name.as_ptr(),
            path.as_ptr(),
            iface.as_ptr(),
            member.as_ptr(),
        )
    })?;
    if member == c"req_radio_states_change" {
        let states = 7u32;
        if unsafe { dbus_message_append_args(m.0, b'u' as i32, &states, b'u' as i32, &states, 0) }
            == 0
        {
            return Err(46);
        }
        unsafe { dbus_message_set_no_reply(m.0, 1) }
    }
    if member == c"disconnect_req" {
        // libconic releases only the caller's reference. Use the PR1.3
        // Internet applet's user disconnect for this single-IAP image.
        let user = 0x8000u32;
        if unsafe { dbus_message_append_args(m.0, b'u' as i32, &user, 0) } == 0 {
            return Err(47);
        }
    }
    if scan {
        let mut iter = Iter::default();
        unsafe { dbus_message_iter_init_append(m.0, &mut iter) }
        let flags = 0u32;
        iter.append(b'u' as i32, ptr::from_ref(&flags).cast())?;
        iter.container(b'a', Some(c"s"), |sub| {
            let kind = c"GPRS".as_ptr();
            sub.append(STRING, ptr::from_ref(&kind).cast())
        })?;
    }
    let mut serial = 0;
    if unsafe { dbus_connection_send(bus.0, m.0, &mut serial) } == 0 {
        return Err(43);
    }
    Ok(serial)
}

#[derive(Default)]
struct Search {
    radio: u32,
    scan: u32,
    seen: bool,
}
impl Search {
    fn begin(&mut self, bus: &Bus) -> Result<()> {
        unsafe {
            dbus_bus_add_match(bus.0,c"type='signal',sender='com.nokia.icd2',interface='com.nokia.icd2',member='scan_result_sig'".as_ptr(),null_mut())
        }
        // Observe the original dialog service's response, never its payload.
        unsafe {
            dbus_bus_add_match(
                bus.0,
                c"type='signal',sender='com.nokia.icd_ui',member='passwd'".as_ptr(),
                null_mut(),
            )
        }
        self.radio = method(
            bus,
            c"com.nokia.mce",
            c"/com/nokia/mce/request",
            c"com.nokia.mce.request",
            c"get_radio_states",
            false,
        )?;
        self.scan = method(bus, ICD, ICD_PATH, ICD, c"scan_req", true)?;
        Ok(())
    }
    fn poll(&mut self, bus: &Bus) -> Result<()> {
        if unsafe { dbus_connection_read_write(bus.0, 0) } == 0 {
            return Err(44);
        }
        for _ in 0..16 {
            let raw = unsafe { dbus_connection_pop_message(bus.0) };
            if raw.is_null() {
                break;
            }
            let m = Message(raw);
            let serial = unsafe { dbus_message_get_reply_serial(m.0) };
            if serial != 0 && serial == self.radio {
                let mut state = 0u32;
                report(
                    if unsafe { dbus_message_get_args(m.0, null_mut(), b'u' as i32, &mut state, 0) }
                        == 0
                    {
                        153
                    } else if state & 7 == 7 {
                        b'M'
                    } else {
                        160 + (state & 7) as u8
                    },
                );
            } else if serial != 0 && serial == self.scan {
                report(if unsafe { dbus_message_get_type(m.0) } == 2 {
                    b'Y'
                } else {
                    154
                });
            } else if unsafe {
                dbus_message_is_signal(m.0, c"com.nokia.icd_ui".as_ptr(), c"passwd".as_ptr())
            } != 0
            {
                report(b'E');
            } else if !self.seen
                && unsafe { dbus_message_is_signal(m.0, ICD.as_ptr(), c"scan_result_sig".as_ptr()) }
                    != 0
            {
                let mut it = Iter::default();
                if unsafe { dbus_message_iter_init(m.0, &mut it) } != 0 {
                    loop {
                        if unsafe { dbus_message_iter_get_arg_type(&mut it) } == b'a' as i32 {
                            let mut bytes = it.child();
                            if unsafe { dbus_message_iter_get_arg_type(&mut bytes) } == b'y' as i32
                            {
                                let mut data = [0u8; 32];
                                let mut n = 0;
                                while n < data.len()
                                    && unsafe { dbus_message_iter_get_arg_type(&mut bytes) }
                                        == b'y' as i32
                                {
                                    unsafe {
                                        dbus_message_iter_get_basic(
                                            &mut bytes,
                                            ptr::from_mut(&mut data[n]).cast(),
                                        )
                                    }
                                    n += 1;
                                    if !bytes.next() {
                                        break;
                                    }
                                }
                                if &data[..n] == IAP.to_bytes()
                                    || &data[..n] == IAP.to_bytes_with_nul()
                                {
                                    self.seen = true;
                                    report(b'Z')
                                }
                            }
                        }
                        if !it.next() {
                            break;
                        }
                    }
                }
            }
        }
        Ok(())
    }
}

extern "C" fn client_status(_: Ptr, m: Ptr, _: Ptr) -> i32 {
    if unsafe { dbus_message_is_signal(m, c"com.nokia.icd".as_ptr(), c"status_changed".as_ptr()) }
        != 0
    {
        report(b'O')
    }
    if unsafe { dbus_message_get_type(m) } == 3 {
        for (name, code) in [
            (c"org.freedesktop.DBus.Error.AccessDenied", 170u8),
            (c"org.freedesktop.DBus.Error.ServiceUnknown", 171),
            (c"org.freedesktop.DBus.Error.UnknownMethod", 172),
        ] {
            if unsafe { dbus_message_is_error(m, name.as_ptr()) } != 0 {
                report(code)
            }
        }
    }
    1
}

fn request() -> Result<Ptr> {
    unsafe {
        let bus = dbus_bus_get(SYSTEM, null_mut());
        if bus.is_null() {
            return Err(32);
        }
        dbus_connection_setup_with_g_main(bus, null_mut());
        if dbus_connection_add_filter(bus, client_status, null_mut(), null_mut()) == 0 {
            return Err(45);
        }
        let con = con_ic_connection_new();
        if con.is_null()
            || g_signal_connect_data(
                con,
                c"connection-event".as_ptr(),
                event,
                null_mut(),
                null_mut(),
                0,
            ) == 0
        {
            return Err(33);
        }
        if con_ic_connection_connect_by_id(con, IAP.as_ptr(), 0) == 0 {
            return Err(34);
        }
        report(b'R');
        Ok(con)
    }
}

fn parameter(m: &Message) -> Option<u8> {
    let mut args = Iter::default();
    // Matches the exact ssv signature before reading any variant. Borrowed
    // strings never outlive the incoming method call.
    unsafe {
        if dbus_message_iter_init(m.0, &mut args) == 0 {
            return None;
        }
        let mut iface: Str = null();
        let mut key: Str = null();
        dbus_message_iter_get_basic(&mut args, ptr::from_mut(&mut iface).cast());
        if CStr::from_ptr(iface) != CTX || !args.next() {
            return None;
        }
        dbus_message_iter_get_basic(&mut args, ptr::from_mut(&mut key).cast());
        if !args.next() {
            return None;
        }
        let mut item = args.child();
        if dbus_message_iter_get_arg_type(&mut item) != STRING {
            return None;
        }
        let mut value: Str = null();
        dbus_message_iter_get_basic(&mut item, ptr::from_mut(&mut value).cast());
        crate::parameter(
            CStr::from_ptr(key).to_bytes(),
            CStr::from_ptr(value).to_bytes(),
        )
    }
}

#[derive(PartialEq)]
enum Phase {
    Idle,
    Created,
    Configured,
    Opening,
    Up,
    Closing,
    Down,
}

struct Adapter {
    state: State,
    pid: i32,
    phase: Phase,
    ready: bool,
    sim: bool,
    up_at: i64,
    addresses: [[u8; 16]; 2],
}

impl Iter {
    fn property(&mut self, key: Text, signature: Text, data: *const c_void) -> Result<()> {
        let name = key.as_ptr();
        self.container(b'e', None, |entry| {
            entry.append(STRING, ptr::from_ref(&name).cast())?;
            entry.container(b'v', Some(signature), |v| {
                v.append(signature.to_bytes()[0].into(), data)
            })
        })
    }
}

fn counter(path: Text) -> Result<u64> {
    let mut buf = [0u8; 32];
    // One decimal sysfs attribute, never copied to a diagnostic report.
    let n = unsafe {
        let fd = open(path.as_ptr(), 0);
        if fd < 0 {
            return Err(48);
        }
        let n = read(fd, buf.as_mut_ptr(), buf.len());
        close(fd);
        n
    };
    if n <= 0 {
        return Err(48);
    }
    core::str::from_utf8(&buf[..n as usize])
        .ok()
        .and_then(|s| s.trim_end().parse().ok())
        .ok_or(48)
}

impl Adapter {
    fn context(&self, m: &Message) -> Result<Message> {
        let mut iface: Str = null();
        if unsafe { dbus_message_get_args(m.0, null_mut(), STRING, &mut iface, 0) } == 0
            || iface.is_null()
            || unsafe { CStr::from_ptr(iface) } != CTX
        {
            return m.error(c"org.freedesktop.DBus.Error.UnknownInterface");
        }
        let reply = m.reply()?;
        let mut root = Iter::default();
        unsafe { dbus_message_iter_init_append(reply.0, &mut root) };
        let [ip, dns] = &self.addresses;
        root.container(b'a', Some(c"{sv}"), |array| {
            for (key, value) in [
                (c"APN", c"cmnet"),
                (c"PDPType", c"IP"),
                (c"NetIF", c"rmnet0"),
                (
                    c"PDPAddress",
                    CStr::from_bytes_until_nul(ip).map_err(|_| 49)?,
                ),
                (
                    c"PDNSAddress",
                    CStr::from_bytes_until_nul(dns).map_err(|_| 49)?,
                ),
                (c"SDNSAddress", c""),
            ] {
                let p = value.as_ptr();
                array.property(key, c"s", ptr::from_ref(&p).cast())?;
            }
            array.property(c"Connected", c"b", ptr::from_ref(&1i32).cast())?;
            for (name, path) in [
                (c"RxBytes", c"/sys/class/net/rmnet0/statistics/rx_bytes"),
                (c"TxBytes", c"/sys/class/net/rmnet0/statistics/tx_bytes"),
            ] {
                let bytes = counter(path)?;
                array.property(name, c"t", ptr::from_ref(&bytes).cast())?;
            }
            Ok(())
        })?;
        Ok(reply)
    }

    fn call(&mut self, bus: &Bus, m: &Message) -> Result<()> {
        let root = m.matches(bus, GPRS, GPRS_PATH);
        let ctx = m.matches(bus, GPRS, PATH);
        let identity = !cfg!(pr13_upstart)
            && m.matches(bus, SIM, SIM_PATH)
            && m.method(c"com.nokia.csd.SIM.Identity", c"GetIMSI", c"");
        if !root && !ctx && !identity {
            if cfg!(pr13_upstart) {
                return bus.send(m.error(c"org.freedesktop.DBus.Error.UnknownMethod")?);
            }
            if unsafe { cellular_sender_pid(dbus_message_get_sender(m.0)) } == self.pid as u32 {
                if m.matches(bus, SIM, SIM_PATH) {
                    report(b'J')
                }
                if m.matches(bus, NET, NET_PATH) {
                    report(b'W')
                }
            }
            return bus.send(m.handle(bus, self.state)?);
        }
        let ours = unsafe { cellular_sender_pid(dbus_message_get_sender(m.0)) } == self.pid as u32;
        if identity {
            if !self.sim && ours {
                self.sim = true;
                report(b'S')
            }
            return bus.send(m.reply()?.strings(CARD, None)?);
        }
        if root && (m.method(PROPERTIES, c"GetAll", c"s") || m.method(PROPERTIES, c"Get", c"ss")) {
            if ours && !self.ready {
                self.ready = true;
                report(b'G')
            }
            return bus.send(m.handle(bus, self.state)?);
        }
        if !ours {
            return bus.send(m.error(c"org.freedesktop.DBus.Error.AccessDenied")?);
        }
        if ctx && self.phase == Phase::Up && m.method(PROPERTIES, c"GetAll", c"s") {
            let reply = self.context(m)?;
            report(b'g');
            return bus.send(reply);
        }
        if root
            && (self.phase == Phase::Idle || cfg!(daily) && self.phase == Phase::Down)
            && m.method(GPRS, c"Create", c"")
        {
            #[cfg(daily)]
            {
                self.addresses = [[0; 16]; 2];
                STOPPING.store(false, Ordering::Relaxed);
                CONNECTED.store(false, Ordering::Relaxed);
            }
            let response = m.reply()?;
            let path = PATH.as_ptr();
            if unsafe { dbus_message_append_args(response.0, b'o' as i32, &path, 0) } == 0 {
                return Err(35);
            }
            self.phase = Phase::Created;
            report(b'N');
            return bus.send(response);
        }
        if ctx
            && matches!(self.phase, Phase::Created | Phase::Configured)
            && m.method(PROPERTIES, c"Set", c"ssv")
        {
            if let Some(code) = parameter(m) {
                if code == b'A' {
                    self.phase = Phase::Configured
                }
                report(code);
                return bus.send(m.reply()?);
            }
            report(144);
        } else if ctx && self.phase == Phase::Configured && m.method(CTX, c"Connect", c"") {
            self.phase = Phase::Opening;
            report(b'K');
            return bus.send(m.reply()?);
        } else if ctx && self.phase == Phase::Up && m.method(CTX, c"Delete", c"") {
            // PR1.3 deletes the active context directly. Acknowledge the
            // request now and defer both signals until WDS and RMNET close.
            self.phase = Phase::Closing;
            STOPPING.store(true, Ordering::Relaxed);
            report(b'D');
            return bus.send(m.reply()?);
        } else {
            report(if root {
                145
            } else if m.method(PROPERTIES, c"GetAll", c"s") {
                146
            } else if m.method(CTX, c"Delete", c"") {
                180
            } else if m.method(CTX, c"Connect", c"") {
                181
            } else if m.method(CTX, c"Disconnect", c"") {
                182
            } else if m.method(PROPERTIES, c"Get", c"ss") {
                183
            } else {
                147
            });
        }
        bus.send(m.error(c"org.freedesktop.DBus.Error.InvalidArgs")?)
    }
    fn pump(&mut self, bus: &Bus, con: Ptr) -> Result<()> {
        let mut bytes = [0; 9];
        let n = unsafe { recv(0, bytes.as_mut_ptr(), bytes.len(), 0x40) };
        if n < 0 {
            return Ok(());
        }
        if cfg!(daily) && n == 1 && bytes[0] == b'W' {
            // ICD2 may already have accepted a manual selection. Do not
            // create a second reference when that operation is in flight.
            if self.phase == Phase::Down && !con.is_null() {
                if unsafe { con_ic_connection_connect_by_id(con, IAP.as_ptr(), 0) } == 0 {
                    return Err(34);
                }
                report(b'r');
            }
        } else if n == 2 && bytes[0] == b'S' && bytes[1] <= 5 {
            let old = self.state;
            self.state.bars = bytes[1];
            // The daily CSNet plugin receives the live signal from the serving
            // sampler. Retain the modem measurement without a second publisher.
            if cfg!(pr13_upstart) {
                report(200 + self.state.bars);
                return Ok(());
            }
            unsafe {
                if self.state.bars == 0 {
                    context_provider_set_null(KEYS[4].as_ptr());
                } else {
                    context_provider_set_integer(KEYS[4].as_ptr(), self.state.bars.into());
                }
            }
            bus.changed(old, self.state)?;
            report(200 + self.state.bars);
        } else if n == 8 && self.phase == Phase::Opening {
            let ip = crate::address(bytes[..4].try_into().unwrap());
            let dns = crate::address(bytes[4..8].try_into().unwrap());
            let fields = [
                c"IP".as_ptr(),
                c"cmnet".as_ptr(),
                c"rmnet0".as_ptr(),
                ip.as_ptr().cast(),
                dns.as_ptr().cast(),
                c"".as_ptr(),
            ];
            let message = Message::signal(PATH, CTX, c"Connected")?;
            let mut iter = Iter::default();
            unsafe { dbus_message_iter_init_append(message.0, &mut iter) }
            for field in &fields {
                iter.append(STRING, ptr::from_ref(field).cast())?
            }
            bus.send(message)?;
            self.addresses = [ip, dns];
            self.phase = Phase::Up;
            self.up_at = unsafe { g_get_monotonic_time() };
            if !cfg!(pr13_upstart) {
                unsafe { context_provider_set_boolean(KEYS[5].as_ptr(), 1) }
            }
            report(b'L');
        } else if n == 1
            && bytes[0] == 0
            && (self.phase == Phase::Closing
                || cfg!(daily) && matches!(self.phase, Phase::Opening | Phase::Up))
        {
            // A rejected start or the RAM deadline can withdraw the
            // context independently of an ICD2 Delete request.
            STOPPING.store(true, Ordering::Relaxed);
            let handoff = cfg!(daily) && self.phase == Phase::Closing;
            self.phase = Phase::Down;
            bus.send(Message::signal(PATH, CTX, c"Disconnected")?)?;
            if !cfg!(pr13_upstart) {
                unsafe { context_provider_set_boolean(KEYS[5].as_ptr(), 0) }
            }
            report(b'F');
            bus.send(Message::signal(PATH, CTX, c"Deleted")?)?;
            report(b'X');
            if handoff {
                bus.send(Message::signal(GPRS_PATH, GPRS, c"Available")?)?;
                report(b'a');
            }
        } else {
            return Err(36);
        }
        Ok(())
    }
}

// The UI exercise uses the original desktop service and Browser Exec line.
// No subscriber values, page titles or command input cross the socket.
fn launch(args: &[Text]) -> Result<i32> {
    let mut argv = [null(); 8];
    for (out, arg) in argv.iter_mut().zip(args) {
        *out = arg.as_ptr()
    }
    let pid = unsafe { fork() };
    if pid == 0 {
        unsafe {
            close(0);
            open(c"/dev/null".as_ptr(), 0);
            execv(argv[0], argv.as_ptr());
            _exit(99)
        }
    }
    if pid < 0 { Err(40) } else { Ok(pid) }
}
fn mark(path: Text) -> Result<()> {
    unsafe {
        let fd = open(path.as_ptr(), 0xc1, 0o600u32);
        if fd < 0 {
            return Err(41);
        }
        close(fd);
    }
    Ok(())
}
#[derive(Default)]
struct Apps {
    step: u8,
    settings: i32,
    start: i64,
}
impl Apps {
    fn tick(&mut self, now: i64) -> Result<()> {
        let elapsed = now - self.start;
        match self.step {
            0 => {
                self.start = now;
                self.settings = launch(&[
                    c"/usr/bin/qdbus",
                    c"com.nokia.DuiControlPanel",
                    c"/",
                    c"com.nokia.DuiControlPanelIf.appletPage",
                    c"Internet",
                ])?;
            }
            1 if elapsed >= 6_000_000 => {
                let mut status = -1;
                if unsafe { waitpid(self.settings, &mut status, 1) } == self.settings && status == 0
                {
                    report(b'T')
                } else {
                    report(149)
                }
                mark(c"/tmp/mobile-settings")?;
            }
            2 if elapsed >= 10_000_000 => {
                launch(&[
                    c"/usr/bin/invoker",
                    c"--type=m",
                    c"/usr/bin/grob",
                    c"http://example.com/",
                ])?;
                report(b'Q');
            }
            3 if elapsed >= (26_000 + PAGE_WAIT_MS) * 1000 => {
                mark(c"/tmp/mobile-page")?;
                report(b'H')
            }
            _ => return Ok(()),
        }
        self.step += 1;
        Ok(())
    }
}

#[cfg(daily)]
fn owner(service: Text) -> Option<i32> {
    unsafe extern "C" {
        fn cellular_owner(
            service: Str,
            pid: *mut u32,
            uid: *mut u32,
            owner: *mut c_char,
            capacity: usize,
        ) -> bool;
    }
    let (mut pid, mut uid) = (0, 0);
    let mut name = [0; 128];
    // Qt checks system-bus identity and rejects an owner on the session bus.
    let ok = unsafe {
        cellular_owner(
            service.as_ptr(),
            &mut pid,
            &mut uid,
            name.as_mut_ptr(),
            name.len(),
        )
    };
    (ok && uid == 1000 && pid > 1 && pid <= i32::MAX as u32).then_some(pid as i32)
}

#[cfg(daily)]
fn wait_icd(bus: &Bus) -> Result<i32> {
    let until = unsafe { g_get_monotonic_time() } + 10000000;
    let mut wlan = false;
    while unsafe { g_get_monotonic_time() } < until {
        if !wlan && owner(c"com.nokia.wlancond").is_some() {
            wlan = true;
            report(b'w');
        }
        if let Some(pid) = owner(ICD) {
            return Ok(pid);
        }
        unsafe {
            cellular_events();
            dbus_connection_read_write(bus.0, 25);
        }
    }
    Err(37)
}

fn serve() -> Result<()> {
    report(b'B');
    unsafe { g_type_init() }
    // Make the volatile APN available before taking the GPRS name. The
    // retail ICD pre-start waits on that name, WLAN and the real SIM.
    if cfg!(pr13_upstart) {
        profile()?;
    }
    let bus = Bus::open()?;
    let provider = if cfg!(pr13_upstart) {
        None
    } else {
        Some(Provider::new()?)
    };
    method(
        &bus,
        c"com.nokia.mce",
        c"/com/nokia/mce/request",
        c"com.nokia.mce.request",
        c"req_radio_states_change",
        false,
    )?;
    unsafe { dbus_connection_flush(bus.0) }
    if let Some(provider) = &provider {
        provider.publish(INITIAL);
        profile()?;
    }
    #[cfg(daily)]
    let pid = wait_icd(&bus)?;
    #[cfg(not(daily))]
    let pid = unsafe { fork() };
    #[cfg(not(daily))]
    if pid == 0 {
        unsafe {
            close(0);
            open(c"/dev/null".as_ptr(), 0);
            let exe = c"/usr/sbin/icd2".as_ptr();
            execl(exe, exe, c"-l2".as_ptr(), null::<c_char>());
            _exit(99)
        }
    }
    if pid < 0 {
        return Err(37);
    }
    report(b'I');
    let mut driver = Adapter {
        state: INITIAL,
        pid,
        phase: Phase::Idle,
        ready: false,
        sim: false,
        up_at: 0,
        addresses: [[0; 16]; 2],
    };
    let start = unsafe { g_get_monotonic_time() };
    let mut con: Ptr = null_mut();
    let mut stopping = false;
    let mut apps = Apps::default();
    let mut dialogs = cfg!(all(pr13_upstart, daily));
    let mut announced = false;
    let scans = Bus::client()?;
    let mut search = Search::default();
    loop {
        if !cfg!(daily) && unsafe { waitpid(pid, null_mut(), 1) } == pid {
            return Err(38);
        }
        if unsafe { dbus_connection_read_write(bus.0, 5) } == 0 {
            return Err(39);
        }
        for _ in 0..32 {
            let raw = unsafe { dbus_connection_pop_message(bus.0) };
            if raw.is_null() {
                break;
            }
            let m = Message(raw);
            if unsafe { dbus_message_get_type(raw) } == 1 {
                driver.call(&bus, &m)?
            }
        }
        unsafe {
            cellular_events();
            for _ in 0..8 {
                if g_main_context_iteration(null_mut(), 0) == 0 {
                    break;
                }
            }
        }
        if let Err(e) = driver.pump(&bus, con) {
            #[cfg(not(daily))]
            unsafe {
                kill(pid, 15);
            }
            return if driver.phase == Phase::Down {
                Ok(())
            } else {
                Err(e)
            };
        }
        let now = unsafe { g_get_monotonic_time() };
        if driver.ready && !announced && (cfg!(daily) || now - start >= 750_000) {
            if !cfg!(pr13_upstart) {
                bus.changed(State::EMPTY, driver.state)?;
            }
            bus.send(Message::signal(GPRS_PATH, GPRS, c"Available")?)?;
            bus.send(Message::signal(GPRS_PATH, GPRS, c"Attached")?)?;
            announced = true;
        }
        if !cfg!(resident)
            && announced
            && search.scan == 0
            && (cfg!(daily) || now - start >= 1_250_000)
        {
            search.begin(&scans)?
        }
        search.poll(&scans)?;
        // A Create before ICD has resolved the SIM and enumerated the IAP
        // results in an immediate Delete. Use the actual GPRS scan result.
        let ready = if cfg!(daily) {
            con.is_null() && search.seen && owner(c"com.nokia.icd_ui").is_some()
        } else {
            now - start >= 4_500_000
        };
        if !cfg!(resident) && con.is_null() && announced && ready {
            method(&scans, ICD, ICD_PATH, ICD, c"scan_cancel_req", false)?;
            if unsafe { dbus_bus_name_has_owner(scans.0, c"com.nokia.icd_ui".as_ptr(), null_mut()) }
                != 0
            {
                report(b'i')
            } else {
                report(184)
            }
            con = request()?
        }
        if driver.ready && !dialogs {
            // conndlgs signals readiness to the original Upstart FIFO.
            // A supervised desktop already has the stock reader. A second
            // reader could consume VIDEO_END before the init job receives it.
            if !cfg!(pr13_upstart)
                && unsafe { open(c"/var/run/upstart.fifo".as_ptr(), 0x80800) } < 0
            {
                return Err(42);
            }
            launch(&[
                c"/usr/bin/invoker",
                c"--type=m",
                c"--wait-term",
                c"/usr/bin/conndlgs",
            ])?;
            dialogs = true;
        }
        if !cfg!(mobile_live) && driver.phase == Phase::Up && CONNECTED.load(Ordering::Relaxed) {
            apps.tick(now)?
        }
        if !cfg!(daily)
            && driver.phase == Phase::Up
            && !stopping
            && now - driver.up_at >= (33_000 + PAGE_WAIT_MS + EXTRA_MS) * 1000
        {
            stopping = true;
            STOPPING.store(true, Ordering::Relaxed);
            method(&scans, ICD, ICD_PATH, ICD, c"disconnect_req", false)?;
            report(b'q');
        }
    }
}

#[unsafe(no_mangle)]
extern "C" fn cellular_main(_: Str) -> i32 {
    match serve() {
        Ok(()) => 0,
        Err(code) => {
            report(code as u8);
            code
        }
    }
}

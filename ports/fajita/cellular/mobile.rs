// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 PR1.3 side of the single-context CMNET driver. The private channel
//! is opened only after the paired hardware process verified the primary
//! USIM, non-roaming home PLMN, LTE registration and packet attachment.
use super::*;
use core::ptr;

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
unsafe extern "C" {
    fn cellular_events();
    fn getuid() -> u32;
    fn _exit(code: i32) -> !;
    fn open(file: Str, flags: i32, ...) -> i32;
    fn close(fd: i32) -> i32;
    fn read(fd: i32, b: *mut u8, n: usize) -> isize;
    fn write(fd: i32, b: *const u8, n: usize) -> isize;
    fn recv(fd: i32, b: *mut u8, n: usize, flags: i32) -> isize;
    fn g_get_monotonic_time() -> i64;
    fn g_type_init();
    fn g_main_context_iteration(context: Ptr, block: i32) -> i32;
    fn conn_settings_open(kind: i32, id: Str) -> Ptr;
    fn conn_settings_set_string(obj: Ptr, key: Str, value: Str) -> i32;
    fn conn_settings_set_bool(obj: Ptr, key: Str, value: i32) -> i32;
    fn conn_settings_close(obj: Ptr);
    fn dbus_bus_add_match(bus: Ptr, rule: Str, error: Ptr);
    fn dbus_message_is_signal(message: Ptr, interface: Str, name: Str) -> i32;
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
            if cfg!(pr13_overlay) {
                c"/run/resolv.conf.rmnet0"
            } else if cfg!(daily) {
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

const ICD: Text = c"com.nokia.icd2";

#[cfg(not(daily))]
include!("mobile_check.rs");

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
        let sender = unsafe { cellular_sender_pid(dbus_message_get_sender(m.0)) };
        #[cfg(daily)]
        let ours = sender > 1 && owner(ICD) == Some(sender as i32);
        #[cfg(not(daily))]
        let ours = sender == self.pid as u32;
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
        if !ours || (cfg!(daily) && !self.state.registered() && !m.method(CTX, c"Delete", c"")) {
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
        } else if ctx
            && m.method(CTX, c"Delete", c"")
            && cfg!(daily)
            && matches!(self.phase, Phase::Created | Phase::Configured)
        {
            // No WDS handle has been requested. Release the provisional
            // object so the next selection can start with a fresh APN.
            self.phase = Phase::Down;
            bus.send(m.reply()?)?;
            return bus.send(Message::signal(PATH, CTX, c"Deleted")?);
        } else if ctx
            && (self.phase == Phase::Up || cfg!(daily) && self.phase == Phase::Opening)
            && m.method(CTX, c"Delete", c"")
        {
            // PR1.3 deletes the active context directly. Acknowledge the
            // request now and defer both signals until WDS and RMNET close.
            self.phase = Phase::Closing;
            #[cfg(not(daily))]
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
    fn announce(&self, bus: &Bus) -> Result<()> {
        bus.send(Message::signal(GPRS_PATH, GPRS, c"Available")?)?;
        bus.send(Message::signal(GPRS_PATH, GPRS, c"Attached")?)
    }

    fn pump(&mut self, bus: &Bus) -> Result<()> {
        let mut bytes = [0; 9];
        let n = unsafe { recv(0, bytes.as_mut_ptr(), bytes.len(), 0x40) };
        if n < 0 {
            return Ok(());
        }
        if cfg!(daily) && n == 2 && bytes[0] == b'G' && bytes[1] <= 1 {
            self.state.network = (bytes[1] == 1).then_some(crate::Registration::Home);
            if bytes[1] == 0 {
                bus.send(Message::signal(GPRS_PATH, GPRS, c"Detached")?)?;
                if matches!(self.phase, Phase::Created | Phase::Configured) {
                    self.phase = Phase::Down;
                    bus.send(Message::signal(PATH, CTX, c"Deleted")?)?;
                }
                report(b'u');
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
        } else if cfg!(daily) && n == 8 && self.phase == Phase::Closing {
            // A lease raced with Delete. Wait for the hardware to release
            // its handle without publishing a late Connected signal.
            return Ok(());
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
            #[cfg(not(daily))]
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
            if handoff && self.state.registered() {
                bus.send(Message::signal(GPRS_PATH, GPRS, c"Available")?)?;
                report(b'a');
            }
        } else {
            return Err(36);
        }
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

fn serve() -> Result<()> {
    report(b'B');
    unsafe { g_type_init() }
    // Publish the volatile APN before acquiring the GPRS name. ICD2 may
    // already be running, or may appear later via group-networks.
    if cfg!(pr13_upstart) {
        profile()?;
    }
    let bus = Bus::open()?;
    #[cfg(not(daily))]
    let provider = if cfg!(pr13_upstart) {
        None
    } else {
        Some(Provider::new()?)
    };
    #[cfg(not(daily))]
    {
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
    }
    #[cfg(daily)]
    let pid = 0;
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
    #[cfg(not(daily))]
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
    #[cfg(not(daily))]
    let mut check = Diagnostic::new()?;
    #[cfg(daily)]
    let mut check_owner = {
        // Subscribe before the first lookup. Upstart can start or respawn
        // ICD2 while the APN is online. No periodic D-Bus polling is needed.
        let rule = c"type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='com.nokia.icd2'";
        unsafe { dbus_bus_add_match(bus.0, rule.as_ptr(), null_mut()) };
        true
    };
    let mut announced = false;
    loop {
        #[cfg(daily)]
        if check_owner {
            check_owner = false;
            let current = owner(ICD).unwrap_or(0);
            if current != driver.pid {
                driver.pid = current;
                driver.ready = false;
                announced = false;
                if current > 1 {
                    report(b'I');
                }
            }
        }
        #[cfg(not(daily))]
        if unsafe { waitpid(pid, null_mut(), 1) } == pid {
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
            #[cfg(daily)]
            if unsafe {
                dbus_message_has_sender(raw, c"org.freedesktop.DBus".as_ptr()) != 0
                    && dbus_message_is_signal(
                        raw,
                        c"org.freedesktop.DBus".as_ptr(),
                        c"NameOwnerChanged".as_ptr(),
                    ) != 0
            } {
                check_owner = true;
            }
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
        if let Err(e) = driver.pump(&bus) {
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
        #[cfg(daily)]
        {
            if !driver.state.registered() {
                announced = false;
            } else if !announced && driver.pid > 1 {
                // A late GPRS publisher must not depend on ICD2 querying it first.
                driver.announce(&bus)?;
                announced = true;
            }
        }
        #[cfg(not(daily))]
        check.tick(&bus, &driver, &mut announced)?;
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

// SPDX-License-Identifier: GPL-2.0-or-later
//! PR1.3 CSD call service for the paired phone image.
use super::*;
#[cfg(inbound)]
#[path = "chirp.rs"]
mod chirp;
#[cfg(daily)]
#[path = "sms.rs"]
mod sms;
const CALL: Text = c"com.nokia.csd.Call";
const ROOT: Text = c"/com/nokia/csd/call";
const INST: Text = c"com.nokia.csd.Call.Instance";
const LINE: Text = c"/com/nokia/csd/call/1";
const MODEM: Text = c"com.nokia.SSC.Modem";
const MODEM_PATH: Text = c"/com/nokia/ssc/modem";
const UI: Text = c"Com.Nokia.Telephony.CallUi";
const ACCOUNT: Text = c"/org/freedesktop/Telepathy/Account/ring/tel/ring";
const READY: State = State {
    card: Card::Ready,
    network: Some(crate::Registration::Home),
    bars: 0,
};
unsafe extern "C" {
    fn _exit(status: i32) -> !;
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { _exit(99) }
}

fn array(msg: &Message, sig: Text, fill: impl FnOnce(&mut Iter) -> Result<()>) -> Result<Message> {
    let r = msg.reply()?;
    let mut i = Iter([0; 14]);
    unsafe { dbus_message_iter_init_append(r.0, &mut i) };
    i.container(b'a', Some(sig), fill)?;
    Ok(r)
}
const OBJECT: i32 = b'o' as i32;
const UINT: i32 = b'u' as i32;
const RING: Text = c"org.freedesktop.Telepathy.Connection.ring.tel.ring";
const MANAGER: Text = c"org.freedesktop.Telepathy.ConnectionManager.ring";
const CLIENT: Text = c"org.freedesktop.Telepathy.Client.CallUi";
unsafe extern "C" {
    fn fork() -> i32;
    fn getuid() -> u32;
    fn execv(file: Str, args: *const Str) -> i32;
    fn waitpid(pid: i32, status: *mut i32, flags: i32) -> i32;
    fn setenv(key: Str, value: Str, overwrite: i32) -> i32;
    fn dup2(source: i32, target: i32) -> i32;
    fn recv(fd: i32, buf: *mut u8, len: usize, flags: i32) -> isize;
    fn send(fd: i32, buf: *const u8, len: usize, flags: i32) -> isize;
    fn __errno_location() -> *mut i32;
    fn dbus_bus_name_has_owner(bus: Ptr, name: Str, error: Ptr) -> i32;
    #[cfg(daily)]
    fn dbus_bus_start_service_by_name(
        bus: Ptr,
        name: Str,
        flags: u32,
        reply: *mut u32,
        error: Ptr,
    ) -> i32;
    fn dbus_connection_send_with_reply_and_block(bus: Ptr, m: Ptr, ms: i32, error: Ptr) -> Ptr;
    fn dbus_bus_add_match(bus: Ptr, rule: Str, error: Ptr);
    fn dbus_message_is_signal(m: Ptr, interface: Str, member: Str) -> i32;
    fn dbus_message_set_no_reply(m: Ptr, no: i32);
    fn g_get_monotonic_time() -> i64;
}
fn report(v: u8) -> Result<()> {
    if unsafe { send(0, &v, 1, 0x4000) } == 1 {
        Ok(())
    } else {
        Err(22)
    }
}
#[cfg(daily)]
fn send_packet(bytes: &[u8]) -> Result<()> {
    if unsafe { send(0, bytes.as_ptr(), bytes.len(), 0x4040) } == bytes.len() as isize {
        Ok(())
    } else {
        Err(22)
    }
}
#[cfg(not(all(daily, pr13_overlay)))]
fn spawn(path: Text, acl: bool) -> Result<i32> {
    let pid = unsafe { fork() };
    if pid == 0 {
        let args = [path.as_ptr(), null()];
        unsafe {
            if dup2(1, 0) < 0
                || (acl
                    && setenv(
                        c"LD_PRELOAD".as_ptr(),
                        c"/usr/lib/libfajita-call-mc.so".as_ptr(),
                        1,
                    ) != 0)
            {
                _exit(126)
            }
            execv(path.as_ptr(), args.as_ptr());
            _exit(127)
        }
    }
    if pid > 0 { Ok(pid) } else { Err(23) }
}
fn method(service: Text, path: Text, interface: Text, member: Text) -> Result<Message> {
    Message::owned(unsafe {
        dbus_message_new_method_call(
            service.as_ptr(),
            path.as_ptr(),
            interface.as_ptr(),
            member.as_ptr(),
        )
    })
}
const REQUEST_MS: i32 = 900;
fn request(bus: &Bus, msg: Message) -> Result<Message> {
    request_ms(bus, msg, REQUEST_MS)
}
fn request_ms(bus: &Bus, msg: Message, timeout: i32) -> Result<Message> {
    Message::owned(unsafe {
        dbus_connection_send_with_reply_and_block(bus.0, msg.0, timeout, null_mut())
    })
}
fn owner(bus: &Bus, name: Text) -> bool {
    unsafe { dbus_bus_name_has_owner(bus.0, name.as_ptr(), null_mut()) != 0 }
}
#[cfg(daily)]
fn activated(session: &Bus, service: Text, current: i32) -> Option<i32> {
    let name = service.as_ptr();
    crate::activation_owner(
        current,
        || {
            let mut reply = 0;
            // libdbus returns STARTED or ALREADY_RUNNING after name acquisition.
            let ok = unsafe {
                dbus_bus_start_service_by_name(session.0, name, 0, &mut reply, null_mut())
            };
            (ok != 0).then_some(reply)
        },
        || pid(session, name).ok(),
    )
}

#[cfg(daily)]
fn mission(session: &Bus, current: i32) -> Result<i32> {
    let name = c"org.freedesktop.Telepathy.MissionControl5";
    activated(session, name, current).ok_or(36)
}

#[cfg(all(daily, pr13_overlay))]
fn program(owner: i32, expected: Text) -> bool {
    unsafe extern "C" {
        fn snprintf(out: *mut c_char, size: usize, fmt: Str, ...) -> i32;
        fn readlink(path: Str, buf: *mut c_char, size: usize) -> isize;
        fn strcmp(a: Str, b: Str) -> i32;
    }
    let mut path = [0; 32];
    let mut exe = [0; 64];
    // SAFETY: the fixed /proc path fits even a ten-digit PID. Reserve
    // the final zero for strcmp. Both processes see the same guest root.
    unsafe {
        let format = c"/proc/%d/exe".as_ptr();
        snprintf(path.as_mut_ptr(), path.len(), format, owner);
        readlink(path.as_ptr(), exe.as_mut_ptr(), exe.len() - 1) > 0
            && strcmp(exe.as_ptr(), expected.as_ptr()) == 0
    }
}

#[cfg(all(daily, pr13_overlay))]
fn boosted_call_ui(owner: i32) -> bool {
    unsafe extern "C" {
        fn snprintf(out: *mut c_char, size: usize, fmt: Str, ...) -> i32;
        fn fopen(path: Str, mode: Str) -> Ptr;
        fn fgets(buf: *mut c_char, len: i32, file: Ptr) -> *mut c_char;
        fn fclose(file: Ptr) -> i32;
        fn strstr(s: Str, needle: Str) -> Str;
        fn strchr(s: Str, c: i32) -> Str;
        fn strcmp(a: Str, b: Str) -> i32;
    }
    if owner <= 1 || !program(owner, c"/usr/bin/applauncherd.bin") {
        return false;
    }
    let mut path = [0; 48];
    let mut line = [0; 512];
    // SAFETY: fixed /proc path fits a ten-digit PID and fgets NUL-terminates.
    unsafe {
        snprintf(path.as_mut_ptr(), path.len(), c"/proc/%d/maps".as_ptr(), owner);
        let f = fopen(path.as_ptr(), c"r".as_ptr());
        if f.is_null() {
            return false;
        }
        let mut app = false;
        let mut booster = false;
        while !fgets(line.as_mut_ptr(), line.len() as i32, f).is_null() {
            let name = strchr(line.as_ptr(), b'/' as i32);
            if name.is_null() || strstr(line.as_ptr(), c" r-xp ".as_ptr()).is_null() {
                continue;
            }
            app |= strcmp(name, c"/usr/bin/call-ui\n".as_ptr()) == 0;
            booster |= strcmp(name, c"/usr/lib/applauncherd/libmbooster.so\n".as_ptr()) == 0;
            if app && booster {
                break;
            }
        }
        fclose(f);
        app && booster
    }
}

#[cfg(all(daily, pr13_overlay))]
fn call_ui_service(session: &Bus) -> Result<i32> {
    unsafe extern "C" {
        fn dbus_bus_get_unix_user(bus: Ptr, name: Str, error: Ptr) -> core::ffi::c_ulong;
    }
    let owner = activated(session, UI, 0).ok_or(38)?;
    let uid = unsafe { dbus_bus_get_unix_user(session.0, UI.as_ptr(), null_mut()) };
    if uid == 1000 && boosted_call_ui(owner) && pid(session, UI.as_ptr()) == Ok(owner) {
        Ok(owner)
    } else {
        Err(38)
    }
}

#[cfg(all(daily, pr13_overlay))]
fn ring_service(session: &Bus, current: i32) -> Result<i32> {
    unsafe extern "C" {
        fn dbus_bus_get_unix_user(bus: Ptr, name: Str, error: Ptr) -> core::ffi::c_ulong;
    }
    crate::ring_owner(current, activated(session, MANAGER, current), |owner| {
        let uid = unsafe { dbus_bus_get_unix_user(session.0, MANAGER.as_ptr(), null_mut()) };
        uid == 1000
            && program(owner, crate::RING_PROGRAM)
            && pid(session, MANAGER.as_ptr()) == Ok(owner)
    })
}

#[cfg(all(daily, pr13_overlay))]
fn wait_for_csd() -> Result<()> {
    let clock = || unsafe { g_get_monotonic_time() };
    let deadline = clock() + crate::timing::PHONE_READY_MS * 1000;
    let bus = Bus::client()?;
    let dbus = c"org.freedesktop.DBus";
    let query = |member, value: Text| {
        let msg = method(dbus, c"/org/freedesktop/DBus", dbus, member)?.strings(value, None)?;
        let ms = crate::ring_timeout(deadline, clock()).ok_or(126)?;
        request_ms(&bus, msg, ms.min(REQUEST_MS))
    };
    let rule = c"type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='com.nokia.csd.SMS'";
    query(c"AddMatch", rule)?;
    let sample = query(c"NameHasOwner", sms::SMS)?;
    let mut owned = 0u32;
    if unsafe { dbus_message_get_args(sample.0, null_mut(), b'b' as i32, &mut owned, 0) } == 0 {
        return Err(126);
    }
    let change = |ms| {
        // A signal could already be queued behind the synchronous name reply.
        let raw = unsafe { dbus_connection_pop_message(bus.0) };
        if raw.is_null() {
            return (unsafe { dbus_connection_read_write(bus.0, ms) } != 0).then_some(false);
        }
        let m = Message(raw);
        // SAFETY: all three names remain borrowed from the live message.
        let (mut name, mut old, mut new): (Str, Str, Str) = (null(), null(), null());
        unsafe {
            if dbus_message_has_sender(m.0, dbus.as_ptr()) == 0
                || dbus_message_has_path(m.0, c"/org/freedesktop/DBus".as_ptr()) == 0
                || dbus_message_is_signal(m.0, dbus.as_ptr(), c"NameOwnerChanged".as_ptr()) == 0
            {
                return Some(false);
            }
            if dbus_message_get_args(
                m.0,
                null_mut(),
                STRING,
                &mut name,
                STRING,
                &mut old,
                STRING,
                &mut new,
                0,
            ) == 0
                || name.is_null()
                || old.is_null()
                || new.is_null()
            {
                return None;
            }
            crate::acquired(
                sms::SMS,
                CStr::from_ptr(name),
                CStr::from_ptr(old),
                CStr::from_ptr(new),
            )
        }
    };
    let number = |member, name| {
        let reply = query(member, name).ok()?;
        let mut value = 0u32;
        let ok = unsafe { dbus_message_get_args(reply.0, null_mut(), UINT, &mut value, 0) };
        (ok != 0).then_some(value)
    };
    let owner = |name| i32::try_from(number(c"GetConnectionUnixProcessID", name)?).ok();
    let owners = || (owner(CALL), owner(sms::SMS));
    let verified = |id| {
        number(c"GetConnectionUnixUser", sms::SMS) == Some(1000) && program(id, c"/bin/telephony")
    };
    crate::ring_ready(deadline, clock, owned != 0, change, owners, verified)
        .then_some(())
        .ok_or(126)
}

#[cfg(all(daily, pr13_overlay))]
fn activate_ring(args: [&CStr; 3]) -> i32 {
    unsafe extern "C" {
        fn getenv(key: Str) -> Str;
    }
    // SAFETY: the environment is read before entering any libraries that
    // might change it. Use the same session address rule as the supervisor.
    let kind = unsafe { getenv(c"DBUS_STARTER_BUS_TYPE".as_ptr()) };
    let address = unsafe { getenv(c"DBUS_STARTER_ADDRESS".as_ptr()) };
    if unsafe { getuid() } != 1000
        || kind.is_null()
        || address.is_null()
        || !crate::ring_activation(args, unsafe { CStr::from_ptr(kind) }, unsafe {
            CStr::from_ptr(address)
        })
        || wait_for_csd().is_err()
    {
        return 126;
    }
    // No fork, alternate program, session owner, or inherited system connection.
    let program = crate::RING_PROGRAM.as_ptr();
    unsafe { execv(program, [program, null()].as_ptr()) };
    127
}

fn pid(bus: &Bus, name: Str) -> Result<i32> {
    let dbus = c"org.freedesktop.DBus";
    let msg = method(
        dbus,
        c"/org/freedesktop/DBus",
        dbus,
        c"GetConnectionUnixProcessID",
    )?;
    let mut id = 0u32;
    if unsafe { dbus_message_append_args(msg.0, STRING, &name, 0) } == 0 {
        return Err(24);
    }
    let r = request(bus, msg)?;
    if unsafe { dbus_message_get_args(r.0, null_mut(), UINT, &mut id, 0) } == 0 || id <= 1 {
        return Err(24);
    }
    Ok(id as i32)
}
fn ui_path(session: &Bus) -> Option<Text> {
    for path in [c"/Call", c"/", c"/Com/Nokia/Telephony/CallUi"] {
        let m = method(
            UI,
            path,
            c"org.freedesktop.DBus.Introspectable",
            c"Introspect",
        )
        .ok()?;
        if let Ok(reply) = request(session, m) {
            let mut ptr: Str = null();
            if unsafe { dbus_message_get_args(reply.0, null_mut(), STRING, &mut ptr, 0) } != 0 {
                let xml = unsafe { CStr::from_ptr(ptr) }.to_bytes();
                if xml.windows(UI.to_bytes().len()).any(|w| w == UI.to_bytes()) {
                    return Some(path);
                }
            }
        }
    }
    None
}
fn invoke(session: &Bus, path: Text, member: Text, target: &CStr) -> Result<()> {
    let m = method(UI, path, UI, member)?;
    let msg = if member == c"RequestCallToContact" {
        let msg = m.strings(ACCOUNT, Some(target))?;
        if unsafe {
            dbus_message_append_args(
                msg.0,
                UINT,
                &0u32,
                STRING,
                &c"".as_ptr(),
                b'b' as i32,
                &0u32,
                0,
            )
        } == 0
        {
            return Err(50);
        }
        msg
    } else {
        unsafe { dbus_message_set_no_reply(m.0, 1) };
        m
    };
    session.send(msg)?;
    unsafe { dbus_connection_flush(session.0) };
    Ok(())
}
// Keep the CSD dispatch loop running while the original UI waits for Ring.
// Neither the returned call UID nor the content of errors leaves this process.
fn session_events(session: &Bus, seen: &mut u32) -> Result<()> {
    if unsafe { dbus_connection_read_write(session.0, 0) } == 0 {
        return Err(51);
    }
    for _ in 0..32 {
        let ptr = unsafe { dbus_connection_pop_message(session.0) };
        if ptr.is_null() {
            break;
        }
        let m = Message(ptr);
        let kind = unsafe { dbus_message_get_type(m.0) };
        let code = match kind {
            2 if unsafe { dbus_message_has_signature(m.0, c"s".as_ptr()) } != 0 => 20,
            3 => {
                let names = [
                    c"Com.Nokia.Telephony.CallUi.Error.UnknownAccountPath",
                    c"Com.Nokia.Telephony.CallUi.Error.Unspecified",
                    c"Com.Nokia.Telephony.CallUi.Error.UnexpectedChannelType",
                    c"org.freedesktop.DBus.Error.UnknownMethod",
                    c"org.freedesktop.DBus.Error.AccessDenied",
                ];
                21 + names
                    .iter()
                    .position(|name| unsafe { dbus_message_is_error(m.0, name.as_ptr()) } != 0)
                    .unwrap_or(names.len()) as u8
            }
            4 if unsafe { dbus_message_is_signal(m.0, UI.as_ptr(), c"CommandFailed".as_ptr()) }
                != 0 =>
            {
                27
            }
            4 if unsafe { dbus_message_is_signal(m.0, UI.as_ptr(), c"NewCall".as_ptr()) } != 0 => {
                28
            }
            4 if unsafe {
                dbus_message_is_signal(
                    m.0,
                    c"org.freedesktop.Telepathy.Connection.Interface.Requests".as_ptr(),
                    c"NewChannels".as_ptr(),
                )
            } != 0 =>
            {
                29
            }
            4 if cfg!(daily)
                && unsafe {
                    dbus_message_is_signal(
                        m.0,
                        c"org.maemo.Playback.Manager".as_ptr(),
                        c"PrivacyOverride".as_ptr(),
                    )
                } != 0 =>
            {
                #[cfg(daily)]
                {
                    let mut mode = 0u32;
                    if unsafe {
                        dbus_message_get_args(m.0, null_mut(), b'b' as i32, &mut mode, 0)
                    } != 0
                        && let Some(on) = crate::privacy_speaker(mode)
                    {
                        send_packet(&[b'a', u8::from(on)])?;
                    }
                }
                continue;
            }
            _ => continue,
        };
        if *seen & (1 << code) == 0 {
            *seen |= 1 << code;
            report(code)?;
        }
    }
    Ok(())
}
fn instance(m: Message) -> Result<Message> {
    let line = LINE.as_ptr();
    if unsafe { dbus_message_append_args(m.0, OBJECT, &line, 0) } == 0 {
        Err(25)
    } else {
        Ok(m)
    }
}
fn status(bus: &Bus, state: u32) -> Result<()> {
    let m = Message::signal(LINE, INST, c"CallStatus")?;
    let (causetype, cause) = if cfg!(daily) {
        #[cfg(daily)]
        {
            crate::call_status_cause(state)
        }
        #[cfg(not(daily))]
        {
            (if state == 9 { 1u32 } else { 0 }, if state == 9 { 3u32 } else { 0 })
        }
    } else if state == 9 {
        (1u32, 3u32)
    } else {
        (0u32, 0u32)
    };
    if unsafe { dbus_message_append_args(m.0, UINT, &state, UINT, &causetype, UINT, &cause, 0) }
        == 0
    {
        return Err(26);
    }
    bus.send(m)
}
fn terminated(bus: &Bus) -> Result<()> {
    bus.send(Message::signal(LINE, INST, c"Terminated")?)
}
fn created(bus: &Bus, incoming: bool, target: &CStr) -> Result<()> {
    let m = instance(Message::signal(
        ROOT,
        CALL,
        if incoming { c"Coming" } else { c"Created" },
    )?)?;
    bus.send(m.strings(target, None)?)
}
struct Bridge {
    digits: [u8; 22],
    ring: i32,
    permitted: bool,
    sending: bool,
    offered: bool,
    answered: bool,
    ended: bool,
    pending: Option<Message>,
    released: bool,
}
impl Bridge {
    fn clear_digits(&mut self) {
        for byte in &mut self.digits {
            // SAFETY: byte is a live, exclusively owned byte. Erase dialed
            // numbers once the call finishes, fails, or is replaced.
            unsafe { core::ptr::write_volatile(byte, 0) };
        }
    }
    fn target(&self) -> Result<&CStr> {
        let target = CStr::from_bytes_until_nul(&self.digits).map_err(|_| 52)?;
        if target.to_bytes().is_empty() {
            Err(52)
        } else {
            Ok(target)
        }
    }
    fn handle(&mut self, bus: &Bus, check: &Bus, m: Message) -> Result<()> {
        let msg = if !cfg!(pr13_upstart)
            && m.matches(bus, SIM, SIM_PATH)
            && (m.method(c"com.nokia.csd.SIM.Identity", c"GetICCID", c"")
                || m.method(c"com.nokia.csd.SIM.Identity", c"GetIMSI", c""))
        {
            m.reply()?.strings(c"fajita-ram", None)?
        } else if m.matches(bus, CALL, ROOT) && m.method(CALL, c"GetEmergencyNumbers", c"") {
            array(&m, c"(suu)", |_| Ok(()))?
        } else if !cfg!(pr13_upstart)
            && m.matches(bus, MODEM, MODEM_PATH)
            && m.method(MODEM, c"GetProperties", c"")
        {
            // This client starts only after the live snapshot has confirmed
            // online, primary USIM ready, home registration and attachment.
            array(&m, c"{sv}", |dict| {
                for field in [
                    Field::string(c"RequestedMode", c"Normal"),
                    Field::string(c"ModemState", c"Normal"),
                    Field::string(c"PowerState", c"PowerOn"),
                    Field::string(c"SimState", c"Ready"),
                    Field::string(c"NetState", c"Registered"),
                    Field::string(c"ServiceState", c"Active"),
                ] {
                    dict.container(b'e', None, |entry| {
                        entry.append(STRING, (&field.name as *const Str).cast())?;
                        entry.variant(&field)
                    })?;
                }
                Ok(())
            })?
        } else if m.matches(bus, CALL, ROOT)
            && m.method(CALL, c"GetCallInfoAll", c"")
            && !self.sending
            && !self.offered
        {
            array(&m, c"(oubbbbbs)", |_| Ok(()))?
        } else if cfg!(daily) && m.matches(bus, CALL, ROOT) && m.method(CALL, c"CreateWith", c"su") {
            let from = unsafe { dbus_message_get_sender(m.0) };
            if from.is_null() || pid(check, from) != Ok(self.ring) {
                m.error(c"org.freedesktop.DBus.Error.AccessDenied")?
            } else if !self.permitted || self.ended || self.sending || self.offered {
                m.error(c"com.nokia.csd.Call.Error.NotAvailable")?
            } else {
                let mut number: Str = null();
                let mut flags = 0u32;
                if unsafe {
                    dbus_message_get_args(
                        m.0,
                        null_mut(),
                        STRING,
                        &mut number,
                        UINT,
                        &mut flags,
                        0,
                    )
                } == 0
                    || number.is_null()
                {
                    m.error(c"com.nokia.csd.Call.Error.InvalidAddress")?
                } else if flags != 0 {
                    report(30)?;
                    m.error(c"com.nokia.csd.Call.Error.NotAllowed")?
                } else {
                    #[cfg(daily)]
                    {
                        let bytes = unsafe { CStr::from_ptr(number) }.to_bytes();
                        if !crate::dial_number(bytes) {
                            report(31)?;
                            m.error(c"com.nokia.csd.Call.Error.InvalidAddress")?
                        } else {
                            self.clear_digits();
                            self.digits[..bytes.len()].copy_from_slice(bytes);
                            self.sending = true;
                            self.released = false;
                            self.pending = Some(m);
                            let mut frame = [0u8; 22];
                            frame[0] = b'd';
                            frame[1..1 + bytes.len()].copy_from_slice(bytes);
                            let res = send_packet(&frame[..1 + bytes.len()]);
                            for byte in &mut frame {
                                // SAFETY: erase dialed digits from the stack buffer.
                                unsafe { core::ptr::write_volatile(byte, 0) };
                            }
                            return res;
                        }
                    }
                    #[cfg(not(daily))]
                    m.error(c"com.nokia.csd.Call.Error.NotAvailable")?
                }
            }
        } else if m.matches(bus, CALL, ROOT)
            && m.method(CALL, c"CreateWith", c"su")
            && !cfg!(inbound)
            && self.permitted
            && !self.sending
            && !self.offered
            && !self.ended
        {
            let mut number: Str = null();
            let mut flags = 0u32;
            let from = unsafe { dbus_message_get_sender(m.0) };
            if !from.is_null()
                && pid(check, from) == Ok(self.ring)
                && unsafe {
                    dbus_message_get_args(m.0, null_mut(), STRING, &mut number, UINT, &mut flags, 0)
                } != 0
                && flags == 0
                && unsafe { CStr::from_ptr(number) } == self.target()?
            {
                self.sending = true;
                self.pending = Some(m);
                return report(b'D');
            }
            report(if flags != 0 { 30 } else { 31 })?;
            m.error(c"org.freedesktop.DBus.Error.AccessDenied")?
        } else if m.matches(bus, CALL, LINE)
            && !self.ended
            && (self.sending || self.offered)
            && pid(check, unsafe { dbus_message_get_sender(m.0) }) == Ok(self.ring)
        {
            if cfg!(daily) && self.released && m.method(INST, c"Release", c"") {
                m.reply()?
            } else if !self.released
                && self.offered
                && !self.answered
                && m.method(INST, c"Answer", c"")
            {
                self.answered = true;
                report(b'A')?;
                m.reply()?
            } else if !self.released && m.method(INST, c"Release", c"") {
                self.released = true;
                report(b'H')?;
                m.reply()?
            } else {
                m.error(c"org.freedesktop.DBus.Error.UnknownMethod")?
            }
        } else {
            m.handle(bus, READY)?
        };
        bus.send(msg)
    }
    fn update(&mut self, bus: &Bus, v: u8) -> Result<()> {
        match v {
            b'O' => {
                bus.send(instance(self.pending.take().ok_or(27)?.reply()?)?)?;
                created(bus, false, self.target()?)?;
                status(bus, 1)?;
            }
            #[cfg(daily)]
            b'N' => {
                if let Some(m) = self.pending.take() {
                    bus.send(m.error(c"com.nokia.csd.Call.Error.NotAvailable")?)?;
                }
                self.sending = false;
                self.released = false;
                self.ended = false;
                self.clear_digits();
            }
            b'I' => {
                #[cfg(daily)]
                if let Some(m) = self.pending.take() {
                    bus.send(m.error(c"com.nokia.csd.Call.Error.NotAvailable")?)?;
                    self.sending = false;
                    self.clear_digits();
                }
                self.offered = true;
                created(bus, true, c"")?;
                status(bus, 2)?;
                status(bus, 5)?;
            }
            b'R' => status(bus, 4)?,
            b'C' => status(bus, 8)?,
            b'X' => {
                self.ended = true;
                #[cfg(daily)]
                let pending = self.pending.take();
                #[cfg(not(daily))]
                let pending: Option<Message> = None;
                if let Some(m) = pending {
                    bus.send(m.error(c"com.nokia.csd.Call.Error.NotAvailable")?)?;
                } else {
                    status(bus, if self.released { 9 } else { 10 })?;
                    status(bus, 15)?;
                    status(bus, 0)?;
                    terminated(bus)?;
                }
                if cfg!(daily) {
                    self.sending = false;
                    self.offered = false;
                    self.answered = false;
                    self.released = false;
                    self.ended = false;
                    self.pending = None;
                    self.clear_digits();
                }
            }
            _ => return Err(28),
        }
        unsafe { dbus_connection_flush(bus.0) }
        Ok(())
    }
}
fn run() -> Result<()> {
    if unsafe { getuid() } != 1000 {
        return Err(29);
    }
    // On daily RAM, CSD owns SIM and CSNet and the bearer owns GPRS.
    let bus = if cfg!(daily) {
        Bus::client()?
    } else {
        Bus::open()?
    };
    let check = Bus::client()?;
    let p = unsafe { dbus_bus_get_private(0, null_mut()) };
    if p.is_null() {
        return Err(30);
    }
    let session = Bus(p);
    for &name in if cfg!(pr13_upstart) {
        &[CALL][..]
    } else {
        &[CALL, MODEM][..]
    } {
        if unsafe { dbus_bus_request_name(bus.0, name.as_ptr(), 4, null_mut()) } != 1 {
            return Err(31);
        }
    }
    for rule in [c"type='signal',sender='Com.Nokia.Telephony.CallUi',interface='Com.Nokia.Telephony.CallUi'",c"type='signal',sender='org.freedesktop.Telepathy.Connection.ring.tel.ring',interface='org.freedesktop.Telepathy.Connection.Interface.Requests',member='NewChannels'"] {
        unsafe { dbus_bus_add_match(session.0, rule.as_ptr(),null_mut()) };
    }
    #[cfg(daily)]
    unsafe {
        dbus_bus_add_match(
            session.0,
            c"type='signal',sender='org.maemo.Playback.Manager',interface='org.maemo.Playback.Manager',member='PrivacyOverride'".as_ptr(),
            null_mut(),
        );
    }
    #[cfg(daily)]
    let mut messages = sms::Service::open(&bus)?;
    report(b'B')?;
    // Only the full RAM root has the retail ring activation declaration.
    // Publish Call and SMS before joining or activating the manager.
    #[cfg(all(daily, pr13_overlay))]
    let ring = ring_service(&session, 0)?;
    #[cfg(not(all(daily, pr13_overlay)))]
    let ring = spawn(c"/usr/lib/telepathy/telepathy-ring", false)?;
    let mut bridge = Bridge {
        digits: [0; 22],
        ring,
        permitted: false,
        sending: false,
        offered: false,
        answered: false,
        ended: false,
        pending: None,
        released: false,
    };
    let mut mc = 0;
    let mut ui = 0;
    #[cfg(inbound)]
    let mut pickup = false;
    #[cfg(inbound)]
    let mut chirp = 0;
    #[cfg(inbound)]
    let mut repeated = false;
    let mut seen = 0;
    let mut path = None;
    let mut started_ui = false;
    let mut ready = 0;
    let mut next = 0;
    loop {
        if unsafe {
            dbus_connection_read_write(
                bus.0,
                if cfg!(inbound) && bridge.offered && !bridge.answered {
                    2
                } else {
                    15
                },
            )
        } == 0
        {
            return Err(32);
        }
        for _ in 0..32 {
            let p = unsafe { dbus_connection_pop_message(bus.0) };
            if p.is_null() {
                break;
            }
            let m = Message(p);
            #[cfg(daily)]
            if messages.handle(&bus, &check, &m, ring)? {
                continue;
            }
            if unsafe { dbus_message_get_type(m.0) } == 1 {
                bridge.handle(&bus, &check, m)?
            }
        }
        session_events(&session, &mut seen)?;
        #[cfg(daily)]
        let mut v = [0u8; 201];
        #[cfg(not(daily))]
        let mut v = [0u8; 12];
        let n = unsafe { recv(0, v.as_mut_ptr(), v.len(), 0x40) };
        match n {
            #[cfg(daily)]
            n if n >= 2 && v[0] == b's' && n != 4 => {
                messages.update(&bus, &check, ring, &v[1..n as usize])?
            }
            #[cfg(not(all(daily, pr13_overlay)))]
            4 if ui == -1 => {
                ui = i32::from_le_bytes([v[0], v[1], v[2], v[3]]);
                if ui <= 1 {
                    return Err(37);
                }
            }
            11 if !cfg!(inbound)
                && ui == 0
                && bridge.digits[0] == 0
                && v[..11].iter().all(u8::is_ascii_digit) =>
            {
                bridge.digits[..11].copy_from_slice(&v[..11]);
                bridge.digits[11] = 0;
            }
            1 => match v[0] {
                #[cfg(inbound)]
                b'J' if bridge.permitted && !bridge.offered && !bridge.ended => {
                    pickup = true;
                    bridge.update(&bus, b'I')?;
                }
                #[cfg(inbound)]
                b'Y' if bridge.offered && !bridge.ended && !bridge.answered => pickup = true,
                #[cfg(inbound)]
                key @ (b'Z' | b'z')
                    if bridge.offered
                        && !bridge.ended
                        && !bridge.released
                        && ((key == b'Z' && chirp == 0)
                            || (key == b'z' && chirp == -1 && !repeated)) =>
                {
                    repeated = key == b'z';
                    chirp = chirp::start();
                    if chirp < 0 {
                        report(b'F')?;
                    }
                }
                b'E' => invoke(&session, path.ok_or(33)?, c"EndCall", c"")?,
                other => bridge.update(&bus, other)?,
            },
            0 => return Ok(()),
            -1 if unsafe { *__errno_location() } == 11 => (),
            _ => return Err(34),
        }
        // Mission Control may still be dispatching the channel when the
        // operator responds. AnswerCall has no effect before NewCall.
        #[cfg(inbound)]
        if pickup && seen & (1 << 28) != 0 && !bridge.released && !bridge.ended && !bridge.answered
        {
            pickup = false;
            invoke(&session, path.ok_or(33)?, c"AnswerCall", c"")?;
            report(b'K')?;
        }
        let now = unsafe { g_get_monotonic_time() };
        if now < next {
            continue;
        }
        next = now + 200_000;
        #[cfg(daily)]
        messages.tick(&check, ring, bridge.permitted)?;
        #[cfg(inbound)]
        if chirp > 0 {
            let mut status = 0;
            if unsafe { waitpid(chirp, &mut status, 1) } == chirp {
                report(if status == 0 { b'V' } else { b'F' })?;
                chirp = -1;
            }
        }
        #[cfg(not(all(daily, pr13_overlay)))]
        if ui > 0 && path.is_some() && !bridge.ended && !owner(&session, UI) {
            report(18)?;
            ui = -2;
            #[cfg(daily)]
            {
                path = None;
            }
        }
        // Recheck activated services on the same tick as supervised children.
        #[cfg(all(daily, pr13_overlay))]
        ring_service(&session, ring)?;
        #[cfg(all(daily, not(pr13_overlay)))]
        let children = [(ring, 35)];
        #[cfg(not(daily))]
        let children = [(ring, 35), (mc, 36)];
        #[cfg(not(all(daily, pr13_overlay)))]
        for (id, code) in children {
            let mut status = 0;
            if id > 0 && unsafe { waitpid(id, &mut status, 1) } == id {
                return Err(code);
            }
        }
        #[cfg(daily)]
        if mc > 0 {
            mission(&session, mc)?;
        }
        if mc == 0 && pid(&session, MANAGER.as_ptr()) == Ok(ring) {
            report(b'M')?;
            #[cfg(daily)]
            {
                mc = mission(&session, 0)?;
            }
            #[cfg(not(daily))]
            {
                mc = spawn(c"/usr/lib/telepathy/mission-control-5", true)?;
            }
        } else if ui == 0
            && mc > 0
            && owner(&session, RING)
            && pid(&session, RING.as_ptr()) == Ok(ring)
        {
            #[cfg(daily)]
            if pid(
                &session,
                c"org.freedesktop.Telepathy.AccountManager".as_ptr(),
            ) != Ok(mc)
            {
                return Err(36);
            }
            report(b'T')?;
            #[cfg(all(daily, pr13_overlay))]
            {
                ui = call_ui_service(&session)?;
            }
            #[cfg(not(all(daily, pr13_overlay)))]
            {
                ui = -1;
            }
        } else if ui > 0 && path.is_none() && owner(&session, UI) && owner(&session, CLIENT) {
            if pid(&session, UI.as_ptr()) != Ok(ui) || pid(&session, CLIENT.as_ptr()) != Ok(ui) {
                return Err(38);
            }
            if !started_ui {
                report(b'U')?;
                path = Some(ui_path(&session).ok_or(39)?);
                report(b'P')?;
                ready = if cfg!(daily) { now } else { now + 2_200_000 };
                started_ui = true;
            }
        } else if let Some(path) = path {
            if !bridge.permitted && now >= ready {
                bridge.permitted = true;
                if cfg!(inbound) {
                    report(b'L')?;
                } else {
                    report(b'Q')?;
                    invoke(&session, path, c"RequestCallToContact", bridge.target()?)?;
                }
            }
        }
    }
}
#[unsafe(no_mangle)]
pub extern "C" fn main(_argc: i32, _argv: *const Str) -> i32 {
    #[cfg(all(daily, pr13_overlay))]
    {
        // SAFETY: glibc supplies argc valid NUL-terminated argument strings.
        let arg = |index: usize| unsafe { CStr::from_ptr(*_argv.add(index)) };
        if _argc == 3 {
            return activate_ring([arg(0), arg(1), arg(2)]);
        }
        if _argc != 2 || arg(0) != c"/bin/telephony" || arg(1) != c"service" {
            return 126;
        }
    }
    match run() {
        Ok(()) => 0,
        Err(code) => {
            let _ = report(128 + code as u8);
            code
        }
    }
}

// SPDX-License-Identifier: GPL-2.0-or-later
// Only the separately authorized mobile diagnostic exercises a connection.
use crate::timing::{EXTRA_MS, PAGE_WAIT_MS};
use core::sync::atomic::{AtomicBool, Ordering};

static STOPPING: AtomicBool = AtomicBool::new(false);
static CONNECTED: AtomicBool = AtomicBool::new(false);

unsafe extern "C" {
    fn dbus_bus_name_has_owner(bus: Ptr, name: Str, error: Ptr) -> i32;
    fn dbus_message_set_no_reply(m: Ptr, no_reply: i32);
    fn dbus_message_get_reply_serial(message: Ptr) -> u32;
    fn dbus_connection_add_filter(
        bus: Ptr,
        cb: extern "C" fn(Ptr, Ptr, Ptr) -> i32,
        data: Ptr,
        destroy: Ptr,
    ) -> i32;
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
    fn con_ic_connection_new() -> Ptr;
    fn con_ic_connection_connect_by_id(obj: Ptr, id: Str, flags: u32) -> i32;
    fn con_ic_connection_event_get_status(event: Ptr) -> i32;
    fn con_ic_connection_event_get_error(event: Ptr) -> i32;
    fn con_ic_event_get_iap_id(event: Ptr) -> Str;
    fn fork() -> i32;
    fn execv(file: Str, args: *const Str) -> i32;
    fn execl(file: Str, arg: Str, ...) -> i32;
    fn waitpid(pid: i32, status: *mut i32, flags: i32) -> i32;
    fn kill(pid: i32, sig: i32) -> i32;
}

extern "C" fn event(_: Ptr, value: Ptr, _: Ptr) {
    unsafe {
        let id = con_ic_event_get_iap_id(value);
        let exact = !id.is_null() && CStr::from_ptr(id) == IAP;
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

struct Diagnostic {
    start: i64,
    scans: Bus,
    search: Search,
    con: Ptr,
    apps: Apps,
    stopping: bool,
    dialogs: bool,
}

impl Diagnostic {
    fn new() -> Result<Self> {
        Ok(Self {
            start: unsafe { g_get_monotonic_time() },
            scans: Bus::client()?,
            search: Search::default(),
            con: null_mut(),
            apps: Apps::default(),
            stopping: false,
            dialogs: false,
        })
    }
    fn tick(&mut self, bus: &Bus, driver: &Adapter, sent: &mut bool) -> Result<()> {
        let now = unsafe { g_get_monotonic_time() };
        if driver.ready && !*sent && now - self.start >= 750_000 {
            bus.changed(State::EMPTY, driver.state)?;
            driver.announce(bus)?;
            *sent = true;
        }
        let announced = *sent;
        if announced && self.search.scan == 0 && now - self.start >= 1_250_000 {
            self.search.begin(&self.scans)?
        }
        self.search.poll(&self.scans)?;
        if self.con.is_null() && announced && now - self.start >= 4_500_000 {
            method(&self.scans, ICD, ICD_PATH, ICD, c"scan_cancel_req", false)?;
            if unsafe {
                dbus_bus_name_has_owner(self.scans.0, c"com.nokia.icd_ui".as_ptr(), null_mut())
            } != 0
            {
                report(b'i')
            } else {
                report(184)
            }
            self.con = request()?
        }
        if driver.ready && !self.dialogs {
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
            self.dialogs = true;
        }
        if !cfg!(mobile_live) && driver.phase == Phase::Up && CONNECTED.load(Ordering::Relaxed) {
            self.apps.tick(now)?
        }
        if driver.phase == Phase::Up
            && !self.stopping
            && now - driver.up_at >= (33_000 + PAGE_WAIT_MS + EXTRA_MS) * 1000
        {
            self.stopping = true;
            STOPPING.store(true, Ordering::Relaxed);
            method(&self.scans, ICD, ICD_PATH, ICD, c"disconnect_req", false)?;
            report(b'q');
        }
        Ok(())
    }
}

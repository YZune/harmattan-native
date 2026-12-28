// SPDX-License-Identifier: GPL-2.0-or-later
//! The control socket is inherited from init. No public service can submit
//! events. Each observer is short lived, with the existing init deadline.
use super::bus::{Bus, Field, KEYS, Provider, SERVICES};
use super::{Adapter, Card, HOLD, Registration, STEPS, State, Step, expected};
use core::ffi::{CStr, c_char, c_void};
use core::ptr::null_mut;

type Ptr = *mut c_void;
type Str = *const c_char;
type Result<T> = core::result::Result<T, i32>;

unsafe extern "C" {
    fn _exit(code: i32) -> !;
    fn getuid() -> u32;
    fn __errno_location() -> *mut i32;
    fn usleep(usec: u32) -> i32;
    fn send(fd: i32, data: *const u8, size: usize, flags: i32) -> isize;
    fn recv(fd: i32, data: *mut u8, size: usize, flags: i32) -> isize;
    fn printf(format: Str, ...) -> i32;
    fn cellular_events();
    fn cellular_open() -> Ptr;
    fn cellular_close(client: Ptr);
    fn cellular_query(client: Ptr);
    fn cellular_read(client: Ptr, values: *mut i32, status: Str) -> bool;
    fn cellular_subscribe(key: Str) -> Ptr;
    fn cellular_unsubscribe(property: Ptr);
    fn cellular_value(property: Ptr, expected: *const Field) -> bool;
    fn cellular_owner(
        service: Str,
        pid: *mut u32,
        uid: *mut u32,
        owner: *mut c_char,
        capacity: usize,
    ) -> bool;
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { _exit(120) }
}

fn send_step(step: usize, pid: u32) -> Result<()> {
    const MSG_NOSIGNAL: i32 = 0x4000;
    let packet = [step as u32, pid];
    if unsafe {
        send(
            0,
            packet.as_ptr().cast(),
            size_of_val(&packet),
            MSG_NOSIGNAL,
        )
    } == size_of_val(&packet) as isize
    {
        Ok(())
    } else {
        Err(22)
    }
}

fn receive(block: bool) -> Result<Option<(usize, u32)>> {
    const MSG_DONTWAIT: i32 = 64;
    const MSG_TRUNC: i32 = 32;
    let mut packet = [0u32; 2];
    let n = unsafe {
        recv(
            0,
            packet.as_mut_ptr().cast(),
            size_of_val(&packet),
            MSG_TRUNC | if block { 0 } else { MSG_DONTWAIT },
        )
    };
    match n {
        n if n == size_of_val(&packet) as isize => Ok(Some((packet[0] as usize, packet[1]))),
        -1 if !block && unsafe { *__errno_location() } == 11 => Ok(None),
        _ => Err(23),
    }
}

fn serve() -> Result<()> {
    let mut adapter = Adapter::NEW;
    let mut bus = Bus::open()?;
    let provider = Provider::new()?;
    provider.publish(adapter.state);
    send_step(0, 0)?;
    let mut cursor = 0;
    let mut first_gprs = 0;
    loop {
        unsafe { cellular_events() };
        bus.poll(adapter.state, &mut first_gprs)?;
        if cursor == STEPS.len() {
            continue;
        }
        let Some((request, reserved)) = receive(false)? else {
            continue;
        };
        if request != cursor + 1 || reserved != 0 {
            return Err(24);
        }
        let step = STEPS[cursor];
        let old = adapter.state;
        if !adapter.advance(step) {
            return Err(25);
        }
        if matches!(step, Step::Restart) {
            bus = bus.reopen()?
        }
        if old != adapter.state {
            provider.publish(adapter.state);
            bus.changed(old, adapter.state)?;
        }
        unsafe { cellular_events() };
        cursor = request;
        send_step(cursor, first_gprs)?;
    }
}

type Name = [c_char; 64];

#[derive(PartialEq, Eq)]
struct Owners {
    pid: u32,
    csd: Name,
    context: Name,
}

impl Owners {
    fn read() -> Result<Self> {
        let mut names = [[0; 64]; 4];
        let mut pid = 0;
        for (index, name) in names.iter_mut().enumerate() {
            let (mut process, mut uid) = (0, 0);
            if !unsafe {
                cellular_owner(
                    SERVICES[index].as_ptr(),
                    &mut process,
                    &mut uid,
                    name.as_mut_ptr(),
                    name.len(),
                )
            } || uid != 1000
                || process <= 1
                || (index != 0 && process != pid)
            {
                return Err(30 + index as i32);
            }
            pid = process;
        }
        if names[0] != names[1] || names[0] != names[2] || names[0] == names[3] {
            return Err(34);
        }
        Ok(Self {
            pid,
            csd: names[0],
            context: names[3],
        })
    }
}

struct Client {
    qt: Ptr,
    subscriptions: [Ptr; KEYS.len()],
    codes: [i32; 4],
}

impl Drop for Client {
    fn drop(&mut self) {
        unsafe {
            for sub in self.subscriptions {
                cellular_unsubscribe(sub)
            }
            cellular_close(self.qt)
        }
    }
}

impl Client {
    fn new() -> Result<Self> {
        let mut client = Self {
            qt: unsafe { cellular_open() },
            subscriptions: [null_mut(); KEYS.len()],
            codes: [-1; 4],
        };
        if client.qt.is_null() {
            return Err(42);
        }
        for (sub, key) in client.subscriptions.iter_mut().zip(KEYS) {
            *sub = unsafe { cellular_subscribe(key.as_ptr()) };
            if sub.is_null() {
                return Err(43);
            }
        }
        Ok(client)
    }

    fn observe(&mut self, state: State, changed: bool) -> Result<()> {
        let fields = [
            Field::string(KEYS[0], state.registration().1),
            Field::string(KEYS[1], state.service().1),
            Field::string(KEYS[2], state.operator()),
            Field::string(KEYS[3], state.operator()),
            Field::number(KEYS[4], b'i', state.bars.into()),
            Field::number(KEYS[5], b'b', 0),
            Field::number(KEYS[6], 0, 0),
            Field::number(KEYS[7], 0, 0),
        ];
        let status = match state.network {
            Some(Registration::Home) => c"AtHome",
            None if state.card != Card::Absent => c"UnknownStatus",
            _ => state.registration().0,
        };
        let mut values = [-1; 6];
        let mut missing = 0u32;
        unsafe { cellular_query(self.qt) }
        for _ in 0..180 {
            let known = unsafe {
                cellular_events();
                cellular_read(self.qt, values.as_mut_ptr(), status.as_ptr())
            };
            missing = 0;
            for (index, (sub, field)) in self.subscriptions.iter().zip(&fields).enumerate() {
                if !unsafe { cellular_value(*sub, field) } {
                    missing |= 1 << index
                }
            }
            let [signal, sim, error, actual, want, bars] = values;
            if missing == 0
                && sim == state.card.qt_status()
                && error == 0
                && (!changed || signal == sim)
                && actual == want
                && known
                && bars == i32::from(state.bars)
            {
                self.codes[state.card as usize] = sim;
                return Ok(());
            }
            unsafe { usleep(5000) };
        }
        // Only numeric diagnostics for the synthetic checkpoints.
        unsafe {
            printf(
                c"CELL mismatch mask=%u sim=%d/%d/%d net=%d/%d bars=%d\n".as_ptr(),
                missing,
                values[0],
                values[1],
                values[2],
                values[3],
                values[4],
                values[5],
            )
        };
        Err(45)
    }
}

fn verify(before: bool) -> Result<()> {
    let mut owner = Owners::read()?;
    let mut observer = Client::new()?;
    let dbus = Bus::client()?;
    let (first, last) = if before {
        (0, HOLD)
    } else {
        (HOLD, STEPS.len())
    };
    for index in first..=last {
        let state = expected(index);
        let changed = index > first && state.card != expected(index - 1).card;
        if index > first {
            send_step(index, 0)?;
            let (accepted, pid) = receive(true)?.ok_or(46)?;
            if accepted != index {
                return Err(46);
            }
            if index == 1 {
                unsafe { printf(c"CELL GPRS GetAll pid=%u\n".as_ptr(), pid) };
            }
            if matches!(STEPS[index - 1], Step::Restart) {
                let new = Owners::read()?;
                if new.pid != owner.pid || new.context != owner.context || new.csd == owner.csd {
                    return Err(47);
                }
                owner = new;
            }
        }
        let address = unsafe { CStr::from_ptr(owner.csd.as_ptr()) };
        let transport = dbus.check(address, state);
        let subscriber = observer.observe(state, changed);
        if let Err(err) = transport.and(subscriber) {
            unsafe { printf(c"CELL failed step=%u code=%d\n".as_ptr(), index, err) };
            return Err(err);
        }
    }
    if owner != Owners::read()? {
        return Err(48);
    }
    if before {
        let [a, b, c, d] = observer.codes;
        let summary =
            c"CELL before pid=%u states=%u sim=%d/%d/%d/%d owner_change=1 stale=0 home=4 packet=0\n";
        unsafe { printf(summary.as_ptr(), owner.pid, last + 1, a, b, c, d) };
    } else {
        unsafe {
            printf(
                c"CELL after pid=%u states=%u home=4 loss=0 absent=0 packet=0\n".as_ptr(),
                owner.pid,
                last - first + 1,
            )
        };
    }
    Ok(())
}

fn run(mode: &CStr) -> Result<()> {
    if unsafe { getuid() } != 1000 {
        return Err(2);
    }
    if mode == c"serve" {
        serve()
    } else if mode == c"ready" {
        if receive(true)? != Some((0, 0)) {
            return Err(49);
        }
        let owner = Owners::read()?;
        unsafe {
            printf(
                c"CELL ready pid=%u system=4 session=0\n".as_ptr(),
                owner.pid,
            )
        };
        Ok(())
    } else if mode == c"before" || mode == c"after" {
        verify(mode == c"before")
    } else {
        Err(3)
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn cellular_main(mode: Str) -> i32 {
    // argv[1] is a non-null, NUL-terminated string for the life of main().
    match run(unsafe { CStr::from_ptr(mode) }) {
        Ok(()) => 0,
        Err(code) => code,
    }
}

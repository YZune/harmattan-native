// SPDX-License-Identifier: GPL-2.0-or-later
//! The PR1.3 CSD SMS service and Ring's ShortMessageHandler on the system
//! bus. Keep callback traffic addressed only to the original Ring process.
use super::*;
use crate::text::{Inbox, MAX, Messages, destination};
pub const SMS: Text = c"com.nokia.csd.SMS";
const PATH: Text = c"/com/nokia/csd/sms";
const HANDLER: Text = c"com.nokia.SMS.Ring";
const OBJECT_PATH: Text = c"/com/nokia/sms/ring";
const IFACE: Text = c"com.nokia.ShortMessageHandler";
const INT: i32 = b'i' as i32;
const BYTE: i32 = b'y' as i32;
unsafe extern "C" {
    fn dbus_message_iter_get_fixed_array(iter: *mut Iter, data: *mut *const u8, len: *mut i32);
    fn dbus_message_get_reply_serial(m: Ptr) -> u32;
}

fn packet(b: &[u8]) -> Result<()> {
    if unsafe { send(0, b.as_ptr(), b.len(), 0x4040) } != b.len() as isize {
        return Err(53);
    }
    Ok(())
}
fn status_reply(m: &Message, token: Option<&CStr>, status: i32) -> Result<Message> {
    let mut reply = m.reply()?;
    if let Some(id) = token {
        reply = reply.strings(id, None)?;
    }
    if unsafe { dbus_message_append_args(reply.0, INT, &status, 0) } == 0 {
        return Err(54);
    }
    Ok(reply)
}
fn outgoing(m: &Message, out: &mut Messages) -> Option<[u8; 22]> {
    // Ring calls Send(client, tpdus, service centre) without the optional
    // routing byte. Accept only the USIM default service centre.
    if !m.method(SMS, c"Send", c"saays") {
        return None;
    }
    let mut args = Iter::default();
    let mut list = Iter::default();
    let mut target = None;
    // SAFETY: the complete signature is checked before walking the arrays.
    // All pointers are borrowed from m and copied before returning.
    unsafe {
        dbus_message_iter_init(m.0, &mut args);
        dbus_message_iter_next(&mut args);
        dbus_message_iter_recurse(&mut args, &mut list);
        while dbus_message_iter_get_arg_type(&mut list) == b'a' as i32 {
            let mut item = Iter::default();
            dbus_message_iter_recurse(&mut list, &mut item);
            if dbus_message_iter_get_arg_type(&mut item) != BYTE {
                return None;
            }
            let mut ptr = null();
            let mut n = 0;
            dbus_message_iter_get_fixed_array(&mut item, &mut ptr, &mut n);
            if ptr.is_null() || !(1..=MAX as i32).contains(&n) {
                return None;
            }
            let t = core::slice::from_raw_parts(ptr, n as usize);
            let number = destination(t)?;
            if target.is_some_and(|old| old != number) {
                return None;
            }
            target = Some(number);
            out.set(out.count, t)?;
            if dbus_message_iter_next(&mut list) == 0 {
                break;
            }
        }
        dbus_message_iter_next(&mut args);
        let mut sc: Str = null();
        dbus_message_iter_get_basic(&mut args, (&mut sc as *mut Str).cast());
        if sc.is_null() || !CStr::from_ptr(sc).to_bytes().is_empty() {
            return None;
        }
    }
    target
}
fn token(mut seq: u32) -> [u8; 11] {
    let mut buf = [0; 11];
    for b in buf[..10].iter_mut().rev() {
        *b = b'0' + (seq % 10) as u8;
        seq /= 10;
    }
    buf
}
fn notify_handler(bus: &Bus, check: &Bus, ring: i32, m: Message) -> Result<u32> {
    if pid(check, HANDLER.as_ptr()) != Ok(ring) {
        return Err(55);
    }
    let mut id = 0;
    if unsafe { dbus_connection_send(bus.0, m.0, &mut id) } == 0 {
        return Err(56);
    }
    Ok(id)
}
fn incoming(parts: &Messages, id: &CStr, centre: &CStr, toa: u8) -> Result<Message> {
    let m = method(HANDLER, OBJECT_PATH, IFACE, c"IncomingTpdu")?;
    let mut args = Iter::default();
    unsafe { dbus_message_iter_init_append(m.0, &mut args) }
    args.container(b'a', Some(c"ay"), |list| {
        for i in 0..parts.count {
            list.container(b'a', Some(c"y"), |item| {
                for b in parts.get(i) {
                    item.append(BYTE, (b as *const u8).cast())?;
                }
                Ok(())
            })?;
        }
        Ok(())
    })?;
    let m = m.strings(id, Some(centre))?;
    if unsafe { dbus_message_append_args(m.0, BYTE, &toa, 0) } == 0 {
        return Err(57);
    }
    Ok(m)
}
fn complete(id: &CStr, number: &CStr, ok: bool) -> Result<Message> {
    let m = method(HANDLER, OBJECT_PATH, IFACE, c"OutgoingStatus")?.strings(id, Some(number))?;
    let mut args = Iter::default();
    unsafe { dbus_message_iter_init_append(m.0, &mut args) }
    args.container(b'a', Some(c"u"), |_| Ok(()))?;
    args.container(b'a', Some(c"i"), |a| {
        if !ok {
            a.append(INT, (&1i32 as *const i32).cast())?;
        }
        Ok(())
    })?;
    Ok(m)
}
pub struct Service {
    started: bool,
    ready: bool,
    seq: u32,
    target: [u8; 22],
    tx_id: [u8; 11],
    tx: Messages,
    pos: usize,
    rx: Inbox,
    callbacks: [(u32, bool, u8); 12],
}
impl Service {
    pub fn open(bus: &Bus) -> Result<Self> {
        if unsafe { dbus_bus_request_name(bus.0, SMS.as_ptr(), 4, null_mut()) } != 1 {
            return Err(58);
        }
        Ok(Self {
            started: false,
            ready: false,
            seq: 0,
            target: [0; 22],
            tx_id: [0; 11],
            tx: Messages::new(),
            pos: 0,
            rx: Inbox::new(),
            callbacks: [(0, false, 0); 12],
        })
    }
    pub fn tick(&mut self, check: &Bus, ring: i32, permitted: bool) -> Result<()> {
        if permitted
            && !self.started
            && owner(check, HANDLER)
            && pid(check, HANDLER.as_ptr()) == Ok(ring)
        {
            self.started = true;
            packet(b"sstart")?;
        }
        Ok(())
    }
    fn submit(&self) -> Result<()> {
        let mut msg = [0u8; MAX + 2];
        let t = self.tx.get(self.pos);
        msg[..2].copy_from_slice(b"s>");
        msg[2..2 + t.len()].copy_from_slice(t);
        packet(&msg[..2 + t.len()])
    }
    pub fn handle(&mut self, bus: &Bus, check: &Bus, m: &Message, ring: i32) -> Result<bool> {
        let kind = unsafe { dbus_message_get_type(m.0) };
        if kind == 2 || kind == 3 {
            let serial = unsafe { dbus_message_get_reply_serial(m.0) };
            if let Some((id, rx, count)) = self
                .callbacks
                .iter_mut()
                .find(|v| v.0 != 0 && v.0 == serial)
            {
                *id = 0;
                let sender = unsafe { dbus_message_get_sender(m.0) };
                let mut status = -1i32;
                let valid = kind == 2 && !sender.is_null() && pid(check, sender) == Ok(ring);
                let ok = valid
                    && (!*rx
                        || unsafe {
                            dbus_message_has_signature(m.0, c"iyyyay".as_ptr()) != 0 && {
                                let mut i = Iter::default();
                                dbus_message_iter_init(m.0, &mut i);
                                dbus_message_iter_get_basic(
                                    &mut i,
                                    (&mut status as *mut i32).cast(),
                                );
                                // PR1.3 Ring returns 0x100 after decoding a DELIVER.
                                status == 0x100
                            }
                        });
                if ok {
                    packet(&[b's', if *rx { b'<' } else { b'=' }, *count])?;
                } else {
                    packet(b"sfailed")?;
                }
            }
            return Ok(true);
        }
        if kind != 1 || !m.matches(bus, SMS, PATH) {
            return Ok(false);
        }
        let from = unsafe { dbus_message_get_sender(m.0) };
        let reply = if from.is_null() || pid(check, from) != Ok(ring) {
            m.error(c"org.freedesktop.DBus.Error.AccessDenied")?
        } else if m.method(SMS, c"RefreshIncoming", c"s") {
            m.reply()?
        } else if m.method(SMS, c"Remove", c"ssy") {
            // No disk spool or modem storage. Acknowledgement is idempotent.
            status_reply(m, None, 0)?
        } else if m.method(SMS, c"Send", c"saays") {
            if !self.ready || self.tx.count != 0 {
                status_reply(m, Some(c""), 4)?
            } else if let Some(target) = outgoing(m, &mut self.tx) {
                self.seq = self.seq.checked_add(1).ok_or(59)?;
                self.tx_id = token(self.seq);
                self.target = target;
                self.pos = 0;
                self.submit()?;
                status_reply(
                    m,
                    Some(CStr::from_bytes_with_nul(&self.tx_id).map_err(|_| 59)?),
                    0,
                )?
            } else {
                self.tx.clear();
                status_reply(m, Some(c""), 2)?
            }
        } else {
            m.error(c"org.freedesktop.DBus.Error.UnknownMethod")?
        };
        bus.send(reply)?;
        Ok(true)
    }
    pub fn update(&mut self, bus: &Bus, check: &Bus, ring: i32, data: &[u8]) -> Result<()> {
        let (msg, rx, count) = match data {
            b"r" => {
                self.ready = true;
                return Ok(());
            }
            b"x" => {
                self.ready = false;
                return Ok(());
            }
            b"o" | b"f" if self.tx.count != 0 => {
                let ok = data == b"o";
                self.pos += 1;
                if ok && self.pos < self.tx.count {
                    return self.submit();
                }
                self.tx.clear();
                let msg = complete(
                    CStr::from_bytes_with_nul(&self.tx_id).map_err(|_| 59)?,
                    CStr::from_bytes_until_nul(&self.target).map_err(|_| 59)?,
                    ok,
                )?;
                (msg, false, self.pos as u8)
            }
            [b'<', n, raw @ ..] => {
                let Some((smsc, t)) = raw.split_at_checked(*n as usize) else {
                    return packet(b"sfailed");
                };
                let Some((centre, toa)) = crate::text::service_centre(smsc) else {
                    return packet(b"sfailed");
                };
                let parts = match self.rx.add(t, unsafe { g_get_monotonic_time() }) {
                    Some(Some(parts)) => parts,
                    Some(None) => return Ok(()),
                    None => return packet(b"sfailed"),
                };
                self.seq = self.seq.checked_add(1).ok_or(59)?;
                let msg = incoming(
                    parts,
                    CStr::from_bytes_with_nul(&token(self.seq)).map_err(|_| 59)?,
                    CStr::from_bytes_until_nul(&centre).map_err(|_| 59)?,
                    toa,
                )?;
                let count = parts.count as u8;
                parts.clear();
                (msg, true, count)
            }
            _ => return Err(60),
        };
        let Some(slot) = self.callbacks.iter_mut().find(|v| v.0 == 0) else {
            return packet(b"sfailed");
        };
        *slot = (notify_handler(bus, check, ring, msg)?, rx, count);
        Ok(())
    }
}

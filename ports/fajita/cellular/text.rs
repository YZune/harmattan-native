// SPDX-License-Identifier: GPL-2.0-or-later
//! Preserve the original TPDUs. Only look inside them for addressing and
//! concatenation. PR1.3 libsms-utils handles the alphabet and the text.
pub const MAX: usize = 176;
pub const PARTS: usize = 12;

// The original Ring decoder validates the SMSC before deserializing
// DELIVER. It accepts decimal digits and an optional leading plus. WMS
// supplies either the numeric string or a GSM type followed by semi-octets.
pub fn service_centre(raw: &[u8]) -> Option<([u8; 22], u8)> {
    let mut out = [0; 22];
    let raw = match raw {
        [size, rest @ ..] if *size as usize == rest.len() => rest,
        _ => raw,
    };
    let (first, rest) = raw.split_first()?;
    if first & 0x80 == 0 {
        let number = raw.strip_prefix(b"+").unwrap_or(raw);
        if !(1..=20).contains(&number.len()) || !number.iter().all(u8::is_ascii_digit) {
            return None;
        }
        out[..raw.len()].copy_from_slice(raw);
        return Some((out, if *first == b'+' { 0x91 } else { 0x81 }));
    }
    if !matches!(first, 0x81 | 0x91 | 0xa1) || !(1..=10).contains(&rest.len()) {
        return None;
    }
    let start = usize::from(*first == 0x91);
    if start != 0 {
        out[0] = b'+';
    }
    for (i, byte) in rest.iter().enumerate() {
        let (lo, hi) = (byte & 15, byte >> 4);
        if lo > 9 || hi > 9 && !(hi == 15 && i + 1 == rest.len()) {
            return None;
        }
        out[start + 2 * i] = b'0' + lo;
        if hi != 15 {
            out[start + 2 * i + 1] = b'0' + hi;
        }
    }
    Some((out, *first))
}

pub fn destination(tpdu: &[u8]) -> Option<[u8; 22]> {
    if tpdu.first()? & 3 != 1 {
        return None;
    }
    let n = *tpdu.get(2)? as usize;
    if !(1..=20).contains(&n) {
        return None;
    }
    let mut out = [0u8; 22];
    let start = usize::from(*tpdu.get(3)? == 0x91);
    if start > 0 {
        out[0] = b'+'
    }
    for i in 0..n {
        let d = (tpdu.get(4 + i / 2)? >> (4 * (i % 2))) & 15;
        if d > 9 {
            return None;
        }
        out[start + i] = b'0' + d;
    }
    Some(out)
}

#[derive(Clone, Copy, PartialEq, Default)]
struct Key {
    from: [u8; 12],
    reference: u16,
    count: u8,
    dcs: u8,
    wide: bool,
}
fn part(t: &[u8]) -> Option<(Key, usize)> {
    if t.len() > MAX || t.first()? & 3 != 0 {
        return None;
    }
    let digits = *t.get(1)? as usize;
    if !(1..=20).contains(&digits) {
        return None;
    }
    let pid = 3 + digits.div_ceil(2);
    let mut key = Key {
        count: 1,
        dcs: *t.get(pid + 1)?,
        ..Key::default()
    };
    key.from[..pid - 1].copy_from_slice(t.get(1..pid)?);
    let udl = *t.get(pid + 9)? as usize;
    let data = t.get(pid + 10..)?;
    // GSM 7-bit counts the padded header in septets. UCS-2 counts all
    // octets, but only the text following the UDH must be even in size.
    let header = if t[0] & 0x40 != 0 {
        1 + *data.first()? as usize
    } else {
        0
    };
    if data.len() > 140 || header > data.len() || t[pid] != 0 {
        return None;
    }
    match key.dcs & 0xec {
        0 if data.len() == (udl * 7).div_ceil(8) && header * 8 <= udl * 7 => (),
        8 if data.len() == udl && (udl - header).is_multiple_of(2) => (),
        _ => return None,
    }
    if header == 0 {
        return Some((key, 0));
    }
    let mut udh = &data[1..header];
    let mut index = None;
    while !udh.is_empty() {
        let (h, tail) = udh.split_at_checked(2)?;
        let (value, rest) = tail.split_at_checked(h[1] as usize)?;
        udh = rest;
        let (reference, count, seq) = match (h[0], value) {
            (0, [r, n, i]) => (*r as u16, *n, *i),
            (8, [a, b, n, i]) => (u16::from_be_bytes([*a, *b]), *n, *i),
            (0 | 8, _) => return None,
            _ => continue,
        };
        if index.is_some() || seq == 0 || seq > count || count as usize > PARTS {
            return None;
        }
        key.reference = reference;
        key.wide = h[0] == 8;
        key.count = count;
        index = Some(seq as usize - 1);
    }
    Some((key, index.unwrap_or(0)))
}

pub struct Messages {
    pub data: [[u8; MAX]; PARTS],
    pub size: [u8; PARTS],
    pub count: usize,
}
impl Messages {
    pub const fn new() -> Self {
        Self {
            data: [[0; MAX]; PARTS],
            size: [0; PARTS],
            count: 0,
        }
    }
    pub fn set(&mut self, i: usize, t: &[u8]) -> Option<()> {
        if t.is_empty() || t.len() > MAX || i >= PARTS {
            return None;
        }
        self.data[i][..t.len()].copy_from_slice(t);
        self.size[i] = t.len() as u8;
        self.count = self.count.max(i + 1);
        Some(())
    }
    pub fn get(&self, i: usize) -> &[u8] {
        &self.data[i][..self.size[i] as usize]
    }
    pub fn clear(&mut self) {
        for data in &mut self.data[..self.count] {
            data.fill(0)
        }
        self.size.fill(0);
        self.count = 0;
    }
}

struct Group {
    key: Key,
    until: i64,
    parts: Messages,
}
impl Group {
    fn new() -> Self {
        Self {
            key: Key::default(),
            until: 0,
            parts: Messages::new(),
        }
    }
}
pub struct Inbox([Group; 4]);
impl Inbox {
    pub fn new() -> Self {
        Self(core::array::from_fn(|_| Group::new()))
    }
    pub fn add(&mut self, t: &[u8], now: i64) -> Option<Option<&mut Messages>> {
        let (key, i) = part(t)?;
        for g in &mut self.0 {
            if g.until <= now {
                g.parts.clear()
            }
        }
        let slot = self
            .0
            .iter()
            .position(|g| g.parts.count != 0 && g.key == key)
            .or_else(|| self.0.iter().position(|g| g.parts.count == 0))?;
        let g = &mut self.0[slot];
        if g.parts.count == 0 {
            g.key = key;
            g.until = now + 180_000_000;
        }
        if g.parts.size[i] != 0 && g.parts.get(i) != t {
            return None;
        }
        g.parts.set(i, t)?;
        Some((!g.parts.size[..key.count as usize].contains(&0)).then_some(&mut g.parts))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn smsc_text_and_semi_octets() {
        for raw in [
            b"+12345".as_slice(),
            &[0x91, 0x21, 0x43, 0xf5],
            &[4, 0x91, 0x21, 0x43, 0xf5],
        ] {
            let (number, kind) = service_centre(raw).unwrap();
            assert_eq!(&number[..7], b"+12345\0");
            assert_eq!(kind, 0x91);
        }
        assert_eq!(service_centre(b"1234"), service_centre(&[0x81, 0x21, 0x43]));
        for raw in [
            b"".as_slice(),
            b"+",
            b"123+4",
            &[0x91],
            &[0x81, 0xf1, 0x21],
            &[0x91, 0xff],
            &[0x91; 12],
        ] {
            assert_eq!(service_centre(raw), None);
        }
    }
    #[test]
    fn numeric_destinations() {
        let mut t = [1, 0, 5, 0x81, 0x21, 0x43, 0xf5];
        assert_eq!(&destination(&t).unwrap()[..6], b"12345\0");
        t[3] = 0x91;
        assert_eq!(&destination(&t).unwrap()[..7], b"+12345\0");
        assert_eq!(destination(&t[..6]), None);
        t[4] = 0x2a;
        assert_eq!(destination(&t), None);
    }
    fn message(seq: u8) -> Vec<u8> {
        vec![
            0x40, 3, 0x81, 0x21, 0xf3, 0, 8, 0x62, 0x01, 0x01, 0, 0, 0, 0, 8, 5, 0, 3, 7, 2, seq,
            0x4e, 0x00,
        ]
    }
    #[test]
    fn concatenated_tpdu_order_and_expiry() {
        let mut inbox = Inbox::new();
        assert!(inbox.add(&message(0), 0).is_none());
        assert!(inbox.add(&message(2), 0).unwrap().is_none());
        assert!(inbox.add(&message(2), 1).unwrap().is_none());
        let mut other = message(1);
        other[3] = 0x23;
        assert!(inbox.add(&other, 2).unwrap().is_none());
        let result = inbox.add(&message(1), 3).unwrap().unwrap();
        assert_eq!(result.get(0), message(1));
        assert_eq!(result.get(1), message(2));
        result.clear();
        other[20] = 2;
        assert!(inbox.add(&other, 180_000_003).unwrap().is_none());
        for i in 0..message(1).len() {
            assert!(inbox.add(&message(1)[..i], 0).is_none());
        }
    }

    #[test]
    fn text_units_and_headers() {
        let mut t = message(1);
        for (i, bad) in [(5, 0x7f), (6, 4), (14, 7), (15, 8), (17, 4), (19, 13)] {
            let mut invalid = t.clone();
            invalid[i] = bad;
            assert!(part(&invalid).is_none());
        }
        t[6] = 0;
        t[14] = 9;
        assert!(part(&t).is_some());
        t[14] = 8;
        assert!(part(&t).is_none());
        t[6] = 8;
        t.splice(15..21, [6, 8, 4, 1, 2, 2, 1]);
        t[14] = 9;
        let (key, index) = part(&t).unwrap();
        assert!(key.wide && key.reference == 258 && index == 0);
        t.pop();
        t[14] = 8;
        assert!(part(&t).is_none());
    }
}

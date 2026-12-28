// SPDX-License-Identifier: GPL-2.0-only
//! An unmapped, input-only XID receives the adapter's existing swap events.
//! Observe the EWMH manager, composition owner and actual foreground client.
//! No X input events are generated or intercepted here.
use super::{Reader, long, valid};
use std::io::{self, Read};

impl Reader {
    fn intern(&mut self, name: &str, existing: bool) -> io::Result<u32> {
        let n = name.len();
        valid(n > 0 && n < 128 && name.is_ascii())?;
        let mut msg = vec![0; 8 + n.next_multiple_of(4)];
        msg[..8].copy_from_slice(&[
            16,
            existing as u8,
            (2 + n.div_ceil(4)) as u8,
            0,
            n as u8,
            0,
            0,
            0,
        ]);
        msg[8..8 + n].copy_from_slice(name.as_bytes());
        let reply = self.request(&msg)?;
        valid(long(&reply, 4) == 0)?;
        Ok(long(&reply, 8))
    }
    fn selection(&mut self, name: &str) -> io::Result<u32> {
        let atom = self.intern(name, true)?;
        if atom == 0 {
            return Ok(0);
        }
        let mut msg = [23, 0, 2, 0, 0, 0, 0, 0];
        msg[4..].copy_from_slice(&atom.to_le_bytes());
        let reply = self.request(&msg)?;
        valid(long(&reply, 4) == 0)?;
        Ok(long(&reply, 8))
    }
    fn property(&mut self, id: u32, name: &str) -> io::Result<(u32, u8, Vec<u8>)> {
        let atom = self.intern(name, true)?;
        if atom == 0 {
            return Ok((0, 0, Vec::new()));
        }
        let mut msg = [0u8; 24];
        msg[..4].copy_from_slice(&[20, 0, 6, 0]);
        msg[4..8].copy_from_slice(&id.to_le_bytes());
        msg[8..12].copy_from_slice(&atom.to_le_bytes());
        msg[20..24].copy_from_slice(&256u32.to_le_bytes());
        let reply = self.request(&msg)?;
        let len = long(&reply, 4) as usize;
        let kind = long(&reply, 8);
        let format = reply[1];
        let count = long(&reply, 16) as usize;
        valid(
            len <= 256
                && matches!(format, 0 | 8 | 16 | 32)
                && count <= 1024
                && long(&reply, 12) == 0
                && (kind == 0) == (format == 0)
                && (count * format as usize).div_ceil(32) == len,
        )?;
        let mut data = vec![0; 4 * len];
        self.stream.read_exact(&mut data)?;
        data.truncate(count * format as usize / 8);
        Ok((kind, format, data))
    }
    fn mapped(&mut self, id: u32) -> io::Result<bool> {
        let mut msg = [3, 0, 2, 0, 0, 0, 0, 0];
        msg[4..].copy_from_slice(&id.to_le_bytes());
        let reply = self.request(&msg)?;
        valid(long(&reply, 4) == 3 && reply[26] <= 2)?;
        self.stream.read_exact(&mut [0u8; 12])?;
        Ok(reply[26] == 2)
    }
}

#[derive(Clone, Copy, Default, Debug)]
pub struct Swap {
    pub number: u32,
    pub dx: i32,
    pub us: u32,
    pub grid: u32,
    pub sum: u32,
}

#[derive(Default)]
pub struct Swaps {
    id: u32,
    atom: u32,
    pub latest: Swap,
    redirect: bool,
    generation: u32,
    pub blocked: u32,
}

impl Swaps {
    pub(super) fn new(id: u32) -> Self {
        Self {
            id,
            ..Self::default()
        }
    }

    pub(super) fn event(&mut self, e: &[u8; 32]) -> io::Result<bool> {
        match e[0] {
            28 => {
                // PropertyNotify on our private handoff marker.
                valid(
                    self.atom != 0
                        && long(e, 4) == self.id
                        && long(e, 8) == self.atom
                        && e[16] <= 1,
                )?;
                self.redirect = e[16] == 0;
                self.generation += 1;
            }
            0xa1 => {
                // ClientMessage via XSendEvent after the XShm put
                valid(
                    self.atom != 0
                        && e[1] == 32
                        && long(e, 4) == self.id
                        && long(e, 8) == self.atom,
                )?;
                let swap = Swap {
                    number: long(e, 12),
                    dx: long(e, 16) as i32,
                    us: long(e, 20),
                    grid: long(e, 24),
                    sum: long(e, 28),
                };
                valid(
                    swap.number == self.latest.number.wrapping_add(1)
                        && swap.dx.unsigned_abs() <= 480000
                        && swap.sum <= 37 * 36 * 765,
                )?;
                self.latest = swap;
            }
            _ => return Ok(false),
        }
        Ok(true)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Foreground {
    Home,
    Calculator,
    Other,
}

impl Reader {
    pub fn listen(&mut self) -> io::Result<()> {
        let key = "_FAJITA_SWAP";
        valid(self.swaps.id != 0 && self.selection(key)? == 0)?;
        let atom = self.intern(key, false)?;
        valid(atom != 0)?;
        self.swaps.atom = atom;
        let mut create = [0u8; 36];
        create[..4].copy_from_slice(&[1, 0, 9, 0]); // CreateWindow
        create[4..8].copy_from_slice(&self.swaps.id.to_le_bytes());
        create[8..12].copy_from_slice(&self.root.to_le_bytes());
        create[16..20].copy_from_slice(&[1, 0, 1, 0]);
        create[22] = 2; // InputOnly, never mapped
        create[28..32].copy_from_slice(&(1u32 << 11).to_le_bytes()); // CWEventMask
        create[32..36].copy_from_slice(&(1u32 << 22).to_le_bytes()); // PropertyChange
        self.send(&create)?;
        let mut owner = [0; 16];
        owner[..4].copy_from_slice(&[22, 0, 4, 0]);
        owner[4..8].copy_from_slice(&self.swaps.id.to_le_bytes());
        owner[8..12].copy_from_slice(&atom.to_le_bytes());
        self.send(&owner)?;
        valid(self.selection(key)? == self.swaps.id)
    }

    fn scalar(&mut self, id: u32, name: &str, kind: u32) -> io::Result<u32> {
        let (ty, fmt, data) = self.property(id, name)?;
        if ty == 0 {
            return Ok(0);
        }
        valid(ty == kind && fmt == 32 && data.len() == 4)?;
        Ok(long(&data, 0))
    }

    pub fn manager(&mut self) -> io::Result<u32> {
        let cm = self.selection("_NET_WM_CM_S0")?;
        let prop = "_NET_SUPPORTING_WM_CHECK";
        if cm == 0 || self.scalar(self.root, prop, 33)? != cm || self.scalar(cm, prop, 33)? != cm {
            return Ok(0);
        }
        let (kind, format, name) = self.property(cm, "_NET_WM_NAME")?;
        if kind != self.intern("UTF8_STRING", true)? || format != 8 || name != b"MCompositor" {
            return Ok(0);
        }
        Ok(cm)
    }

    pub fn foreground(&mut self, home: u32, calc: u32) -> io::Result<Foreground> {
        let active = self.scalar(self.root, "_NET_ACTIVE_WINDOW", 33)?;
        if active == 0 || !self.mapped(active)? {
            return Ok(Foreground::Other);
        }
        let pid = self.scalar(active, "_NET_WM_PID", 6)?;
        let (ty, fmt, class) = self.property(active, "WM_CLASS")?;
        let angle = self.scalar(active, "_MEEGOTOUCH_ORIENTATION_ANGLE", 6)?;
        let (kind, bits, clients) = self.property(self.root, "_NET_CLIENT_LIST_STACKING")?;
        if (ty, fmt, angle, kind, bits) != (31, 8, 270, 33, 32)
            || !clients.chunks_exact(4).any(|w| long(w, 0) == active)
        {
            return Ok(Foreground::Other);
        }
        Ok(match class.as_slice() {
            b"meegotouchhome\0Meegotouchhome\0" if pid == home && home > 1 => Foreground::Home,
            b"calc\0Calc\0" if pid == calc && calc > 1 => Foreground::Calculator,
            _ => Foreground::Other,
        })
    }

    pub fn sample(&mut self, frame: &mut [u8]) -> io::Result<bool> {
        // On this connection, the reply follows all earlier PropertyNotify
        // events. Never submit an exposed desktop from an in-flight redirect.
        let generation = self.swaps.generation;
        if self.swaps.redirect {
            self.request(&[43, 0, 1, 0])?; // synchronous GetInputFocus barrier
        } else {
            self.pixels(frame)?;
        }
        if self.swaps.redirect || self.swaps.generation != generation {
            self.swaps.blocked += 1;
            return Ok(false);
        }
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn listener_accepts_only_its_own_ordered_swaps() {
        let mut state = Swaps::new(10);
        state.atom = 21;
        let mut e = [0u8; 32];
        e[0] = 28;
        e[4] = 10;
        e[8] = 21;
        assert_eq!(state.event(&e).ok(), Some(true));
        assert!(state.redirect);
        e[16] = 1;
        assert!(state.event(&e).unwrap() && !state.redirect && state.generation == 2);
        e[0] = 0xa1;
        e[1] = 32;
        e[12] = 1;
        assert!(state.event(&e).unwrap());
        assert!(state.event(&e).is_err());
        for offset in [1, 4, 8, 12, 19, 31] {
            let mut bad = e;
            bad[12] = 2;
            bad[offset] ^= 0x40;
            assert!(state.event(&bad).is_err());
            assert_eq!(state.latest.number, 1);
        }
    }
}

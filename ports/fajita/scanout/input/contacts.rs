// SPDX-License-Identifier: GPL-2.0-or-later
//! Linux type B slots. Coordinates survive a lift because evdev reports
//! only changed axes. An mtev ID belongs to a contact, not to a slot.
#![forbid(unsafe_code)]

use super::touch::{Action, FORWARD, IDLE, MARGIN, MOVE, NONE, Touch, in_view};

const SLOTS: usize = u32::BITS as usize;
pub const LIMIT: usize = 6;

#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct Point {
    id: i32,
    pub x: i32,
    pub y: i32,
}

#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct Contact {
    pub slot: i32,
    pub id: i32,
}

#[derive(Default)]
#[repr(C)]
pub struct Contacts {
    pub slot: [Point; SLOTS],
    count: i32,
    current: i32,
    primary: i32,
    ignore: i32,
    multiple: i32,
    pub active: [Contact; LIMIT],
    // Includes slots rejected for this tracking ID. They must lift before
    // entering the picture or taking a newly available mtev ID.
    assigned: u32,
    pub live: i32,
}

impl Contacts {
    pub fn new(count: i32, current: i32) -> Option<Self> {
        if !(1..=SLOTS as i32).contains(&count) || !(0..count).contains(&current) {
            return None;
        }
        let mut c = Self {
            count,
            current,
            primary: -1,
            ..Self::default()
        };
        c.slot[..count as usize].fill(Point {
            id: -1,
            x: -1,
            y: -1,
        });
        Some(c)
    }

    pub fn select(&mut self, slot: i32) -> bool {
        if !(0..self.count).contains(&slot) {
            return false;
        }
        self.current = slot;
        true
    }

    pub fn tracking_id(&mut self, id: i32) {
        let index = self.current as usize;
        let old = self.slot[index].id;
        if old == id {
            return;
        }
        if id >= 0 {
            // Standby must see even a second finger that lifted before SYN_REPORT.
            if old >= 0 || self.primary >= 0 {
                self.multiple = 1;
            }
            for (i, p) in self.slot[..self.count as usize].iter().enumerate() {
                if i != index && p.id >= 0 {
                    self.multiple = 1;
                    if p.id == id {
                        self.ignore = 1;
                    }
                }
            }
        }
        self.assigned &= !(1 << index);
        self.slot[index].id = id;
    }

    fn end(&mut self, t: &mut Touch) -> Action {
        self.live = 0;
        self.multiple = 0;
        self.assigned = 0;
        self.primary = -1;
        if self.ignore == 0 {
            return t.lift();
        }
        self.ignore = 0;
        let action = t.cancel();
        t.state = IDLE;
        action
    }

    fn cancel(&mut self, t: &mut Touch) -> Action {
        self.ignore = 1;
        t.cancel()
    }

    pub fn ignored(&self) -> bool {
        self.ignore != 0
    }

    pub fn breaks_tap(&self) -> bool {
        self.ignore != 0 || self.multiple != 0
    }

    // Standby and isolated probes only accept a single contact.
    pub fn single(&mut self, t: &mut Touch, enabled: bool, edges: bool) -> Action {
        let mut slot = -1;
        if self.multiple != 0 {
            self.ignore = 1;
        }
        for (i, p) in self.slot[..self.count as usize].iter().enumerate() {
            if p.id >= 0 {
                if slot >= 0 || !enabled {
                    self.ignore = 1;
                }
                slot = i as i32;
            }
        }
        if slot < 0 {
            return self.end(t);
        }
        if self.ignore != 0 || (self.primary >= 0 && slot != self.primary) {
            return self.cancel(t);
        }
        self.primary = slot;
        let p = self.slot[slot as usize];
        t.track(p.x, p.y, edges)
    }

    pub fn panel(&mut self, t: &mut Touch, enabled: bool, edges: bool) -> Action {
        let (mut held, mut visible) = (0u32, 0u32);
        for (i, p) in self.slot[..self.count as usize].iter().enumerate() {
            if p.id >= 0 {
                held |= 1 << i;
                if in_view(p.x, p.y) {
                    visible |= 1 << i;
                }
            }
        }
        if held == 0 {
            return self.end(t);
        }
        if !enabled || self.ignore != 0 {
            return self.cancel(t);
        }
        // Nothing reached X for a deferred margin press. A different
        // finger entering first must start at its own position.
        if t.state == MARGIN
            && self.live != 0
            && visible & !self.assigned != 0
            && visible & self.assigned & (1 << self.primary) == 0
        {
            t.state = IDLE;
            self.live = 0;
        }

        // Compact in order, reserving even lifted IDs through this report.
        let old = self.live as usize;
        let mut used = 0u32;
        self.live = 0;
        for i in 0..old {
            let contact = self.active[i];
            used |= 1 << contact.id;
            let bit = 1 << contact.slot;
            if self.assigned & bit != 0 && (visible & bit != 0 || (i == 0 && t.state == MARGIN)) {
                self.active[self.live as usize] = contact;
                self.live += 1;
            }
        }
        if old != 0 && self.live == 0 {
            // Never join strokes across a replacement of the last slot.
            return self.cancel(t);
        }
        let mut new = held & !self.assigned;
        self.assigned |= new;
        while new != 0 {
            let slot = new.trailing_zeros();
            new &= new - 1;
            if visible & (1 << slot) == 0 && (self.live != 0 || visible != 0) {
                continue;
            }
            let id = used.trailing_ones();
            if id >= LIMIT as u32 {
                break;
            }
            self.active[self.live as usize] = Contact {
                slot: slot as i32,
                id: id as i32,
            };
            self.live += 1;
            used |= 1 << id;
        }

        self.primary = self.active[0].slot;
        let p = self.slot[self.primary as usize];
        let a = t.track(p.x, p.y, edges);
        // A stationary primary can accompany a moving or lifted finger.
        if t.state == FORWARD && a.kind == NONE && (old > 1 || self.live > 1) {
            return Action {
                kind: MOVE,
                x: p.x,
                y: p.y,
            };
        }
        a
    }
}

// SPDX-License-Identifier: GPL-2.0-or-later
//! Assemble the type A event stream for PR1.3 mtev. The C writer maps
//! the fields to native evdev codes and writes the selected span once.
#![forbid(unsafe_code)]

use super::contacts::{Contacts, LIMIT};
use super::touch::{Action, DOWN, MOVE, UP, landscape};

#[derive(Clone, Copy)]
#[repr(u32)]
enum Field {
    Button,
    X,
    Y,
    PositionX,
    PositionY,
    Major,
    Tracking,
    ContactEnd,
    ReportEnd,
}

#[derive(Clone, Copy)]
#[repr(C)]
struct Event {
    field: Field,
    value: i32,
}

const PREFIX: usize = 3; // BTN_TOUCH, ABS_X, ABS_Y
const EVENTS: usize = PREFIX + LIMIT * 5 + 1 + 2;

#[repr(C)]
pub struct Frame {
    events: [Event; EVENTS],
    count: u32,
}

#[derive(Default)]
#[repr(C)]
pub struct Span {
    pub first: u32,
    pub len: u32,
}

impl Frame {
    fn push(&mut self, field: Field, value: i32) {
        self.events[self.count as usize] = Event { field, value };
        self.count += 1;
    }

    fn span(&self, first: u32) -> Span {
        Span {
            first,
            len: self.count - first,
        }
    }

    pub fn report(&mut self, input: Option<&Contacts>, action: Action) -> Span {
        use Field::*;
        if action.kind == UP {
            if self.count == 0 {
                return Span::default();
            }
            // Repeat the entire previous set without the primary axes,
            // then release in a separate SYN_REPORT. No new slots needed.
            self.push(Button, 0);
            self.push(ReportEnd, 0);
            let release = self.span(PREFIX as u32);
            self.count = 0;
            return release;
        }

        let Some(c) = input else {
            return Span::default();
        };
        let start = action.kind == DOWN;
        if !(1..=LIMIT as i32).contains(&c.live)
            || start != (self.count == 0)
            || (!start && action.kind != MOVE)
        {
            return Span::default();
        }
        // The first point may be clipped to the edge. All other positions
        // come from slots, even when their axes did not change this time.
        let (mut x, mut y) = landscape(action.x, action.y);
        self.count = 0;
        self.push(Button, 1);
        self.push(X, x);
        self.push(Y, y);
        for (i, contact) in c.active[..c.live as usize].iter().enumerate() {
            if i != 0 {
                let p = c.slot[contact.slot as usize];
                (x, y) = landscape(p.x, p.y);
            }
            self.push(PositionX, x);
            self.push(PositionY, y);
            self.push(Major, 1);
            self.push(Tracking, contact.id);
            self.push(ContactEnd, 0);
        }
        self.push(ReportEnd, 0);
        self.span(u32::from(!start))
    }
}

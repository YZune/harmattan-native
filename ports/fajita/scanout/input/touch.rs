// SPDX-License-Identifier: GPL-2.0-or-later
//! Physical contact coordinates. Only the PR1.3 window manager interprets a swipe.
#![forbid(unsafe_code)]

pub use crate::geometry::{BOTTOM, H, TOP, W};
use crate::geometry::{WIDTH, source_y};

pub fn in_view(x: i32, y: i32) -> bool {
    (0..W).contains(&x) && (TOP..=BOTTOM).contains(&y)
}

// Xorg sees the landscape canvas. Sample pixel centres as in the display scaler.
pub fn landscape(x: i32, y: i32) -> (i32, i32) {
    let u = ((2 * x + 1) * WIDTH) / (2 * W);
    (source_y(y), WIDTH - 1 - u)
}

pub const NONE: u32 = 0;
pub const DOWN: u32 = 1;
pub const MOVE: u32 = 2;
pub const UP: u32 = 3;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Action {
    pub kind: u32,
    pub x: i32,
    pub y: i32,
}

pub const IDLE: u32 = 0;
pub const FORWARD: u32 = 1;
pub const IGNORED: u32 = 2;
pub const MARGIN: u32 = 3;

#[derive(Debug, Default)]
#[repr(C)]
pub struct Touch {
    pub state: u32,
    x0: i32,
    y0: i32,
    x: i32,
    y: i32,
}

impl Touch {
    pub fn follow_up(&self, a: Action) -> Option<Action> {
        (a.kind == DOWN && a.y != self.y).then_some(Action {
            kind: MOVE,
            x: self.x,
            y: self.y,
        })
    }

    // Diagnostic for the original pull-down. Never decides a gesture.
    pub fn down_delta(&self, a: Action) -> Option<i32> {
        (self.state == IDLE && self.y0 < TOP + 32 && a.y.saturating_sub(self.y0) > 24)
            .then(|| source_y(a.y) - source_y(self.y0.max(TOP)))
    }

    pub fn started_in_view(&self) -> bool {
        in_view(self.x0, self.y0)
    }

    pub fn cancel(&mut self) -> Action {
        let kind = if self.state == FORWARD { UP } else { NONE };
        self.state = IGNORED;
        Action {
            kind,
            x: self.x,
            y: self.y,
        }
    }

    pub fn lift(&mut self) -> Action {
        let state = core::mem::replace(&mut self.state, IDLE);
        if state == FORWARD {
            Action {
                kind: UP,
                x: self.x,
                y: self.y,
            }
        } else {
            Action::default()
        }
    }

    pub fn track(&mut self, x: i32, y: i32, edges: bool) -> Action {
        if self.state == IGNORED {
            return Action::default();
        }
        // A press in a letterbox is deferred until the finger enters the
        // picture. Retain the actual point for the immediate follow-up move.
        if edges && matches!(self.state, IDLE | MARGIN) {
            if !(0..W).contains(&x) || !(0..H).contains(&y) {
                return self.cancel();
            }
            if self.state == IDLE && !in_view(x, y) {
                self.state = MARGIN;
                (self.x0, self.y0) = (x, y);
            }
            if self.state == MARGIN {
                let above = self.y0 < TOP;
                if !in_view(x, y) {
                    return if above == (y < TOP) {
                        Action::default()
                    } else {
                        self.cancel()
                    };
                }
                self.state = FORWARD;
                (self.x, self.y) = (x, y);
                return Action {
                    kind: DOWN,
                    x,
                    y: if above { TOP } else { BOTTOM },
                };
            }
        }
        if !in_view(x, y) {
            return self.cancel();
        }
        let kind = if self.state == IDLE {
            (self.x0, self.y0) = (x, y);
            self.state = FORWARD;
            DOWN
        } else if (self.x, self.y) == (x, y) {
            return Action::default();
        } else {
            MOVE
        };
        (self.x, self.y) = (x, y);
        Action { kind, x, y }
    }
}

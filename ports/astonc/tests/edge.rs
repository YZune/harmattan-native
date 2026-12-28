// SPDX-License-Identifier: GPL-2.0-only
//! Separate, compiled-in motion check. No physical sensor, USB input events,
//! XTest, WM calls, or substitute gesture logic. Send the same 700 ms LEAVE
//! stroke as fajita/ui_check.h through the regular slot and mtev adapter.
#![forbid(unsafe_code)]

use crate::gui::{
    geometry::{H, HEIGHT, TOP, VIEW, W, WIDTH},
    input::Panel,
    routing::{PanelState, TRACKING, X, X_MAX, Y, Y_MAX},
    touch::NONE,
};
use crate::scene::Counts;
use std::time::{Duration, Instant};

const MS: u32 = 700;

#[derive(Default)]
struct Stroke {
    last: Option<u32>,
    released: bool,
}

impl Stroke {
    fn sample(
        &mut self,
        ms: u32,
        mut send: impl FnMut(u16, u16, i32) -> Result<(), u8>,
    ) -> Result<(), u8> {
        if self.released || self.last == Some(ms) {
            return Ok(());
        }
        if self.last.is_none() {
            if ms != 0 {
                return Err(10);
            }
            send(3, TRACKING, 1)?;
        }
        if ms >= MS {
            send(3, TRACKING, -1)?;
            self.released = true;
        } else {
            let x = 2 + (385 * ms / MS) as i32;
            let px = (2 * x + 1) * W / (2 * WIDTH);
            let py = TOP + (2 * 420 + 1) * VIEW / (2 * HEIGHT);
            send(3, X, px * X_MAX / W)?;
            send(3, Y, py * Y_MAX / H)?;
        }
        self.last = Some(ms);
        send(0, 0, 0)
    }
}

pub struct Input {
    panel: Panel,
    state: PanelState,
    stroke: Stroke,
    counts: Counts,
    ready: Option<Instant>,
    start: Option<Instant>,
}

impl Input {
    pub fn start(panel: Panel) -> Result<Self, u8> {
        Ok(Self {
            panel,
            state: PanelState::new(0).ok_or(7)?,
            stroke: Stroke::default(),
            counts: Counts::default(),
            ready: None,
            start: None,
        })
    }

    pub fn begin(&mut self) {
        self.ready = Some(Instant::now());
    }

    pub fn counts(&mut self) -> Result<Counts, u8> {
        if self
            .ready
            .is_some_and(|t| t.elapsed() >= Duration::from_secs(1))
        {
            let now = Instant::now();
            let ms = now
                .duration_since(*self.start.get_or_insert(now))
                .as_millis() as u32;
            self.stroke.sample(ms, |ty, code, v| {
                for a in self.state.apply(ty, code, v).ok_or(7)? {
                    if a.kind != NONE {
                        self.panel.forward(&self.state, a).map_err(|_| 8)?;
                        self.counts.record(a.kind)?;
                    }
                }
                Ok(())
            })?;
            self.counts.reports = self.state.reports as u32;
        }
        Ok(self.counts)
    }

    pub fn finish(self) -> Result<Counts, u8> {
        Ok(self.counts)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::gui::touch::{DOWN, MOVE, UP};
    #[test]
    fn one_timed_contact_reaches_mtev_without_a_hardware_irq() {
        let mut stroke = Stroke::default();
        let mut state = PanelState::new(0).unwrap();
        let mut counts = Counts::default();
        let mut emitted = Vec::new();
        for ms in [0, 0, 8, 280, 472, 699, 700, 900] {
            stroke
                .sample(ms, |ty, code, v| {
                    for a in state.apply(ty, code, v).unwrap() {
                        if a.kind != NONE {
                            counts.record(a.kind)?;
                            emitted.push(a.kind);
                        }
                    }
                    Ok(())
                })
                .unwrap();
        }
        assert_eq!(emitted, [DOWN, MOVE, MOVE, MOVE, MOVE, UP]);
        assert_eq!(state.reports, 6);
        assert_eq!(
            (counts.presses, counts.moves, counts.releases, counts.irqs),
            (1, 4, 1, 0)
        );
        assert!(Stroke::default().sample(300, |_, _, _| Ok(())).is_err());
    }
}

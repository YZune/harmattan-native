// SPDX-License-Identifier: GPL-2.0-only
//! Forward the hardware stream independently of X11 readback and vblank.
//! Only mtev, the original clients and Nokia Swipe interpret gestures.
#![forbid(unsafe_code)]
use crate::gui::{
    input::{self, Panel},
    routing::{Evidence, PanelState},
    touch::NONE,
};
use crate::scene::Counts;
use std::fs::File;
use std::io::{self, Read};
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
};
use std::thread::{self, JoinHandle, sleep};
use std::time::Duration;

struct Shared {
    running: AtomicBool,
    counts: Mutex<Counts>,
}

pub struct Input {
    state: Arc<Shared>,
    task: Option<JoinHandle<Result<Counts, u8>>>,
}

fn pump(
    mut fd: File,
    mut state: PanelState,
    mut panel: Panel,
    shared: &Shared,
) -> Result<Counts, u8> {
    let before = input::interrupts().ok_or(5)?;
    let mut counts = Counts::default();
    let mut data = [0u8; 24 * 128];
    while shared.running.load(Ordering::Acquire) {
        let n = match fd.read(&mut data) {
            Ok(n) if n > 0 && n % 24 == 0 => n,
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                sleep(Duration::from_millis(2));
                continue;
            }
            _ => return Err(6),
        };
        for b in data[..n].chunks_exact(24) {
            let ty = u16::from_le_bytes([b[16], b[17]]);
            let code = u16::from_le_bytes([b[18], b[19]]);
            let value = i32::from_le_bytes(b[20..].try_into().unwrap());
            for a in state.apply(ty, code, value).ok_or(7)? {
                if a.kind == NONE {
                    continue;
                }
                counts.record(a.kind)?;
                panel.forward(&state, a).map_err(|_| 8)?;
            }
        }
        counts.reports = state.reports as u32;
        *shared.counts.lock().map_err(|_| 9)? = counts;
    }
    let after = input::interrupts().ok_or(5)?;
    counts.irqs = u32::try_from(after.checked_sub(before).ok_or(5)?).map_err(|_| 5)?;
    Ok(counts)
}

impl Input {
    pub fn start(panel: Panel) -> Result<Self, u8> {
        let (fd, board) = input::physical(&mut Evidence::default())?;
        let state = Arc::new(Shared {
            running: AtomicBool::new(true),
            counts: Mutex::default(),
        });
        let p = state.clone();
        let task = thread::Builder::new()
            .spawn(move || pump(fd, board, panel, &p))
            .map_err(|_| 9)?;
        Ok(Self {
            state,
            task: Some(task),
        })
    }

    pub fn counts(&self) -> Result<Counts, u8> {
        if self.task.as_ref().is_none_or(JoinHandle::is_finished) {
            return Err(9);
        }
        self.state.counts.lock().map(|s| *s).map_err(|_| 9)
    }

    pub fn finish(mut self) -> Result<Counts, u8> {
        self.state.running.store(false, Ordering::Release);
        self.task.take().ok_or(9)?.join().map_err(|_| 9)?
    }
}

impl Drop for Input {
    fn drop(&mut self) {
        self.state.running.store(false, Ordering::Release);
        if let Some(task) = self.task.take() {
            let _ = task.join();
        }
    }
}

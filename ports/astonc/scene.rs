// SPDX-License-Identifier: GPL-2.0-only
//! Checked PR1.3 desktop session, with an optional edge test.
//! The only visible clients after the Qt preflight are original N9 binaries.
#![forbid(unsafe_code)]

use crate::{
    aa551,
    direct::Input,
    gui, pages,
    session::Desktop,
    xroot::{self, Reader, windows::Foreground},
};
#[cfg(replay)]
#[path = "tests/capture.rs"]
mod capture;
use std::thread::sleep;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Default)]
pub struct Counts {
    pub reports: u32,
    pub presses: u32,
    pub moves: u32,
    pub releases: u32,
    pub irqs: u32,
}

impl Counts {
    pub fn record(&mut self, kind: u32) -> Result<(), u8> {
        use crate::gui::touch::{DOWN, MOVE, UP};
        match kind {
            DOWN => self.presses += 1,
            MOVE => self.moves += 1,
            UP => self.releases += 1,
            _ => return Err(7),
        }
        Ok(())
    }
}

// A root sampled before Home is ready can be skipped. Only cache a
// signature together with the bytes of the corresponding presented page.
#[derive(Default)]
struct Presented {
    data: Vec<u8>,
    signature: u64,
}

impl Presented {
    fn sample(&self, root: &[u8]) -> (bool, u64) {
        if self.data == root {
            (false, self.signature)
        } else {
            (true, gui::signature(root))
        }
    }

    fn update(&mut self, root: &[u8], signature: u64) {
        self.data.clear();
        self.data.extend_from_slice(root);
        self.signature = signature;
    }
}

#[test]
fn skipped_root_cannot_change_the_signature_of_a_repeated_page() {
    let mut shown = Presented::default();
    let home = b"first Home";
    let signature = gui::signature(home);
    assert_eq!(shown.sample(home), (true, signature));
    shown.update(home, signature);
    assert_eq!(shown.sample(b"pending"), (true, gui::signature(b"pending")));
    assert_eq!(shown.sample(home), (false, signature));
}

#[derive(Default)]
pub struct ResultSet {
    stage: u8,
    error: i32,
    pids: [u32; 8],
    reads: u32,
    swaps: u32,
    flips: u32,
    matches: u32,
    blocked: u32,
    home: u64,
    calc: u64,
    returned: u64,
    last: u64,
    input: Counts,
    motion: pages::Travel,
    pub picture: Option<Vec<u8>>,
    #[cfg(replay)]
    pub capture: capture::Capture,
}

impl ResultSet {
    pub fn transfer(error: u8) -> Self {
        Self {
            stage: 1,
            error: error as i32,
            ..Self::default()
        }
    }
    pub fn ok(&self) -> bool {
        self.stage == 20 && self.error == 0
    }
    pub fn incomplete(&mut self) {
        if self.ok() {
            self.stage = 11;
            self.error = 3;
        }
    }
    pub fn summary(&self) -> String {
        let [wm, gl, h, c, t, b, u, g] = self.pids;
        let a = &self.input;
        let m = &self.motion;
        format!(
            " Z{}.{}.{} M{wm}.{gl}.{h}.{c}.{t}.{b}.{u}.{g} F{}.{}.{}.{}.{} H{:016x}.{:016x}.{:016x}.{:016x} Q{}.{}.{}.{}.{} N{}.{}.{}.{}.{}",
            self.stage,
            self.error,
            if cfg!(replay) { 2 } else { cfg!(swipe) as u8 },
            self.reads,
            self.swaps,
            self.flips,
            self.matches,
            self.blocked,
            self.home,
            self.calc,
            self.returned,
            self.last,
            a.reports,
            a.presses,
            a.moves,
            a.releases,
            a.irqs,
            m.points,
            m.min,
            m.max,
            m.elapsed,
            m.gap
        )
    }

    pub fn run(
        qt: gui::Session,
        screen: &mut aa551::Scanout,
        start: Instant,
        mut notify: impl FnMut(u8),
    ) -> Self {
        let mut result = Self::default();
        match result.launch(qt, screen, start, &mut notify) {
            Ok(()) => result.stage = 20,
            Err((stage, err)) => {
                result.stage = stage;
                result.error = err;
            }
        }
        result
    }

    fn launch(
        &mut self,
        qt: gui::Session,
        screen: &mut aa551::Scanout,
        start: Instant,
        notify: &mut impl FnMut(u8),
    ) -> Result<(), (u8, i32)> {
        screen
            .prepare(|p, s| qt.paint(p, s))
            .map_err(|(n, e)| (30 + n, e))?;
        let mut reader = Reader::open().map_err(|_| (2, 1))?;
        let (server, panel) = qt.handoff();
        let mut desktop = Desktop::launch(server, &mut reader).map_err(|e| (3, e as i32))?;
        self.pids = desktop.pids();
        let mut input = Input::start(panel).map_err(|e| (4, e as i32))?;
        notify(29);
        let run = self.observe(&mut desktop, &mut reader, &mut input, screen, start, notify);
        self.input = input.finish().map_err(|e| (4, e as i32))?;
        run?;
        if !desktop.alive() || !screen.healthy() {
            return Err((10, 1));
        }
        desktop.verify(&mut reader).map_err(|e| (10, e as i32))?;
        if !cfg!(replay) && self.input.reports != 0 && self.input.irqs == 0 {
            return Err((10, 2));
        }
        if self.home != pages::HOME || self.picture.is_none() || self.matches == 0 || self.swaps < 3
        {
            return Err((6, 3));
        }
        if cfg!(swipe)
            && (self.calc != pages::CALC
                || self.returned != self.home
                || !self.motion.moved()
                || self.input.moves == 0
                || (self.input.irqs == 0) != cfg!(replay)
                || (cfg!(replay) && self.input.presses != 1)
                || self.input.presses == 0
                || self.input.presses != self.input.releases)
        {
            return Err((9, 1));
        }
        Ok(())
    }

    fn observe(
        &mut self,
        desktop: &mut Desktop,
        reader: &mut Reader,
        input: &mut Input,
        screen: &mut aa551::Scanout,
        start: Instant,
        notify: &mut impl FnMut(u8),
    ) -> Result<(), (u8, i32)> {
        let mut root = vec![0; xroot::BYTES];
        let mut previous = Presented::default();
        let entered = Instant::now();
        let mut home_since = None;
        let mut returned = None;
        let mut calc_since = None;
        let mut start_contact = Counts::default();
        let mut last_swap = 0;
        while !screen.expired()
            && start.elapsed() < Duration::from_secs(60)
            && entered.elapsed() < Duration::from_secs(45)
        {
            if !desktop.alive() {
                return Err((5, 1));
            }
            let stats = input.counts().map_err(|e| (4, e as i32))?;
            #[cfg(replay)]
            let mut meter = capture::Meter::new();
            if !reader.sample(&mut root).map_err(|_| (5, 2))? {
                sleep(Duration::from_millis(3));
                continue;
            }
            #[cfg(replay)]
            meter.mark(0);
            self.reads += 1;
            self.blocked = reader.swaps.blocked;
            let swap = reader.swaps.latest;
            self.swaps = swap.number;
            let fresh = swap.number != last_swap;
            let (changed, signature) = previous.sample(&root);
            self.last = signature;
            let at_home = self.last == pages::HOME;
            let at_calc = self.last == pages::CALC;
            if self.home == 0 && !at_home {
                if entered.elapsed() > Duration::from_secs(14) {
                    return Err((6, 1));
                }
                sleep(Duration::from_millis(8));
                continue;
            }
            let corresponds = fresh && pages::matched(&root, swap);
            if changed || corresponds {
                screen
                    .present(|p, s| {
                        #[cfg(replay)]
                        meter.mark(1);
                        gui::paint(p, s, &root);
                        #[cfg(replay)]
                        meter.mark(2);
                    })
                    .map_err(|(n, e)| (30 + n, e))?;
                #[cfg(replay)]
                meter.mark(3);
                self.flips += 1;
                screen
                    .inspect(|p, s| {
                        if at_home && self.picture.is_none() {
                            self.picture = pages::read_home(p, s, &root);
                            return self.picture.is_some();
                        }
                        pages::check(p, s, &root, at_home || at_calc)
                    })
                    .map_err(|(n, e)| (30 + n, e))?;
                #[cfg(replay)]
                meter.mark(4);
                if corresponds {
                    self.matches += 1;
                    last_swap = swap.number;
                    if self.calc != 0
                        && self.returned == 0
                        && stats.presses > start_contact.presses
                        && !at_home
                        && !at_calc
                    {
                        self.motion.observe(swap, screen.clock.last_us);
                    }
                }
                previous.update(&root, signature);
            }
            if self.home == 0
                && at_home
                && self.matches != 0
                && self.swaps >= 3
                && self.pids[2] != 0
                && reader.foreground(self.pids[2], 0).map_err(|_| (6, 2))? == Foreground::Home
            {
                desktop.verify(reader).map_err(|e| (6, e as i32))?;
                self.home = self.last;
                home_since = Some(Instant::now());
                notify(30);
            }
            if cfg!(swipe)
                && self.pids[3] == 0
                && at_home
                && home_since.is_some_and(|t| t.elapsed() >= Duration::from_secs(6))
            {
                desktop.calculator().map_err(|e| (7, e as i32))?;
                self.pids = desktop.pids();
                calc_since = Some(Instant::now());
            }
            if self.pids[3] > 1 && self.calc == 0 {
                if at_calc
                    && reader
                        .foreground(self.pids[2], self.pids[3])
                        .map_err(|_| (8, 2))?
                        == Foreground::Calculator
                {
                    desktop.verify(reader).map_err(|e| (8, e as i32))?;
                    self.calc = self.last;
                    start_contact = stats;
                    notify(31);
                    #[cfg(replay)]
                    input.begin();
                } else if calc_since.is_some_and(|t| t.elapsed() > Duration::from_secs(14)) {
                    return Err((8, 1));
                }
            }
            #[cfg(replay)]
            if self.calc != 0 && self.returned == 0 {
                self.capture.record(
                    capture::Page {
                        stages: meter.stages,
                        number: self.flips,
                        at: screen.clock.last_us,
                        hash: self.last,
                        swap: if corresponds {
                            swap
                        } else {
                            Default::default()
                        },
                        moving: corresponds
                            && stats.presses > start_contact.presses
                            && !at_home
                            && !at_calc,
                    },
                    &root,
                )?;
            }
            if self.calc != 0
                && at_home
                && self.returned == 0
                && self.motion.moved()
                && stats.releases > start_contact.releases
                && stats.moves > start_contact.moves
                && reader
                    .foreground(self.pids[2], self.pids[3])
                    .map_err(|_| (9, 2))?
                    == Foreground::Home
            {
                self.returned = self.last;
                returned = Some(Instant::now());
                notify(32);
            }
            if returned.is_some_and(|t| t.elapsed() >= Duration::from_secs(5)) {
                break;
            }
            if !changed {
                sleep(Duration::from_millis(5));
            }
        }
        Ok(())
    }
}

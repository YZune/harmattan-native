// SPDX-License-Identifier: GPL-2.0-only
//! Evdev slot conversion and a bounded comparison with Qt's own events.
#![forbid(unsafe_code)]
use super::contacts::Contacts;
use super::geometry::{H, W};
use super::touch::{self, Action, DOWN, MOVE, NONE, Touch, UP};

pub const SLOT: u16 = 0x2f;
pub const X: u16 = 0x35;
pub const Y: u16 = 0x36;
pub const TRACKING: u16 = 0x39;
pub const SLOTS: i32 = 10;
pub const X_MAX: i32 = 20224;
pub const Y_MAX: i32 = 44480;
const LIMIT: usize = 8192;

fn physical(raw: i32, max: i32, size: i32) -> Option<i32> {
    (0..=max)
        .contains(&raw)
        .then(|| (raw * size / max).min(size - 1))
}

pub struct PanelState {
    pub contacts: Contacts,
    tracker: Touch,
    slot: usize,
    pub reports: usize,
    pub peak: i32,
}

impl PanelState {
    pub fn new(slot: i32) -> Option<Self> {
        Some(Self {
            contacts: Contacts::new(SLOTS, slot)?,
            tracker: Touch::default(),
            slot: slot as usize,
            reports: 0,
            peak: 0,
        })
    }

    pub fn apply(&mut self, ty: u16, code: u16, value: i32) -> Option<[Action; 2]> {
        let mut actions = [Action::default(); 2];
        match (ty, code) {
            (0, 3) => return None, // SYN_DROPPED invalidates the slot history
            (3, SLOT) => {
                if !self.contacts.select(value) {
                    return None;
                }
                self.slot = value as usize;
            }
            (3, TRACKING) if (-1..=65535).contains(&value) => self.contacts.tracking_id(value),
            (3, TRACKING) => return None,
            (3, X) => self.contacts.slot[self.slot].x = physical(value, X_MAX, W)?,
            (3, Y) => self.contacts.slot[self.slot].y = physical(value, Y_MAX, H)?,
            (0, 0) => {
                if self.reports >= LIMIT {
                    return None;
                }
                self.reports += 1;
                actions[0] = self.contacts.panel(&mut self.tracker, true, true);
                self.peak = self.peak.max(self.contacts.live);
                actions[1] = self.tracker.follow_up(actions[0]).unwrap_or_default();
            }
            _ => {}
        }
        Some(actions)
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct Point(i32, i32);
impl Point {
    fn distance(self, other: Self) -> u32 {
        self.0.abs_diff(other.0).max(self.1.abs_diff(other.1))
    }
}

#[derive(Default)]
pub struct Trace {
    strokes: Vec<Vec<Point>>,
    moves: usize,
    releases: usize,
}

impl Trace {
    fn down(&self) -> bool {
        self.strokes.len() > self.releases
    }

    fn push(&mut self, kind: u32, at: Point) -> bool {
        if self.moves + self.strokes.len() + self.releases >= LIMIT {
            return false;
        }
        match kind {
            DOWN if !self.down() => self.strokes.push(vec![at]),
            MOVE if self.down() => {
                self.moves += 1;
                self.strokes.last_mut().unwrap().push(at);
            }
            UP if self.down() => {
                self.releases += 1;
                self.strokes.last_mut().unwrap().push(at);
            }
            _ => return false,
        }
        true
    }

    pub fn sent(&mut self, action: Action) -> bool {
        if action.kind == NONE {
            return true;
        }
        let point = if action.kind == UP {
            let Some(&p) = self.strokes.last().and_then(|s| s.last()) else {
                return false;
            };
            p
        } else {
            let (x, y) = touch::landscape(action.x, action.y);
            Point(x, y)
        };
        self.push(action.kind, point)
    }

    pub fn delivered(&mut self, [kind, spontaneous, x, y]: [i32; 4]) -> bool {
        // Qt may coalesce motion. A hover before the press is not a drag.
        if kind == 5 && !self.down() {
            return true;
        }
        if spontaneous != 1 || !(0..854).contains(&x) || !(0..480).contains(&y) {
            return false;
        }
        let kind = match kind {
            2 | 4 => DOWN,
            3 => UP,
            5 => MOVE,
            _ => return false,
        };
        self.push(kind, Point(x, y))
    }

    fn counts(&self) -> String {
        format!("{}.{}.{}", self.strokes.len(), self.moves, self.releases)
    }
}

#[derive(Default)]
pub struct Evidence {
    pub irqs: Option<u32>,
    pub reports: usize,
    pub peak: i32,
    pub sent: Trace,
    pub qt: Trace,
    pub flags: u16,
    pub stage: u8,
}

impl Evidence {
    fn compare(&self) -> (u32, u32) {
        let mut error = 0;
        let mut travel = 0;
        for (a, b) in self
            .sent
            .strokes
            .iter()
            .zip(&self.qt.strokes)
            .take(self.sent.releases.min(self.qt.releases))
        {
            error = error
                .max(a[0].distance(b[0]))
                .max(a.last().unwrap().distance(*b.last().unwrap()));
            // X can merge successive moves, but every delivered coordinate
            // still has to occur in this physical contact, in order.
            let mut index = 0;
            for &point in &b[1..b.len() - 1] {
                let mut dist = point.distance(a[index]);
                if dist > 0 {
                    for (i, &other) in a.iter().enumerate().skip(index) {
                        let d = other.distance(point);
                        if d < dist {
                            index = i;
                            dist = d;
                        }
                        if dist == 0 {
                            break;
                        }
                    }
                }
                error = error.max(dist);
                travel = travel.max(point.distance(b[0]));
            }
        }
        (error, travel)
    }

    pub fn enough(&self) -> bool {
        self.sent.releases >= 2 && self.complete()
    }

    pub fn complete(&self) -> bool {
        if self.reports == 0
            || self.peak < 1
            || self.sent.down()
            || self.qt.down()
            || self.sent.releases == 0
            || self.sent.releases != self.qt.releases
            || self.sent.moves == 0
            || self.qt.moves == 0
        {
            return false;
        }
        let (error, travel) = self.compare();
        error <= 1 && travel >= 24
    }

    pub fn summary(&self) -> String {
        let (error, travel) = self.compare();
        format!(
            " U{} F{:04x} R{}.{} A{} Q{} C{}.{} I{}",
            self.stage,
            self.flags,
            self.reports,
            self.peak,
            self.sent.counts(),
            self.qt.counts(),
            error,
            travel,
            self.irqs.map_or_else(|| "-".into(), |n| n.to_string())
        )
    }
}

#[cfg(test)]
mod tests {
    use super::super::{geometry, landscape};
    use super::*;

    #[test]
    fn coordinate_limits_and_every_panel_centre() {
        for (max, n) in [(X_MAX, W), (Y_MAX, H)] {
            assert_eq!(physical(-1, max, n), None);
            assert_eq!(physical(max + 1, max, n), None);
            assert_eq!(physical(max, max, n), Some(n - 1));
            for i in 0..max {
                assert_eq!(physical(i, max, n), Some(i / 16));
            }
        }
        for x in 0..W {
            for y in 0..H {
                let p = landscape(x as usize, y as usize);
                assert_eq!(p.is_some(), touch::in_view(x, y));
                if let Some((u, v)) = p {
                    assert_eq!((u as i32, v as i32), touch::landscape(x, y));
                }
            }
        }
    }

    #[test]
    fn both_margins_defer_and_release() {
        for x in 0..W {
            for (edge, dir) in [(geometry::TOP, 1), (geometry::BOTTOM, -1)] {
                let mut t = PanelState::new(0).unwrap();
                t.apply(3, TRACKING, 11).unwrap();
                t.apply(3, X, x * 16).unwrap();
                t.apply(3, Y, (edge - dir) * 16).unwrap();
                assert_eq!(t.apply(0, 0, 0).unwrap()[0].kind, NONE);
                t.apply(3, Y, (edge + dir) * 16).unwrap();
                let [press, follow] = t.apply(0, 0, 0).unwrap();
                assert_eq!((press.kind, press.x, press.y), (DOWN, x, edge));
                assert_eq!((follow.kind, follow.y), (MOVE, edge + dir));
                t.apply(3, Y, (edge - dir) * 16).unwrap();
                assert_eq!(t.apply(0, 0, 0).unwrap()[0].kind, UP);
                t.apply(3, TRACKING, -1).unwrap();
                assert_eq!(t.apply(0, 0, 0).unwrap()[0].kind, NONE);
            }
        }
    }

    #[test]
    fn slot_deltas_multitouch_and_overruns() {
        let mut t = PanelState::new(0).unwrap();
        assert!(t.apply(3, SLOT, 10).is_none());
        assert!(t.apply(3, X, X_MAX + 1).is_none());
        assert!(t.apply(3, Y, -1).is_none());
        for slot in [0, 9] {
            t.apply(3, SLOT, slot).unwrap();
            t.apply(3, TRACKING, slot + 1).unwrap();
            t.apply(3, X, X_MAX - slot * 64).unwrap();
            t.apply(3, Y, 10000).unwrap();
        }
        assert_eq!(t.apply(0, 0, 0).unwrap()[0].kind, DOWN);
        assert_eq!(t.contacts.live, 2);
        t.apply(3, X, 1000).unwrap();
        assert_eq!(t.apply(0, 0, 0).unwrap()[0].kind, MOVE);
        assert_eq!(t.contacts.slot[9].y, 625);
        assert!(t.apply(0, 3, 0).is_none());
    }

    #[test]
    fn delivery_requires_real_motion_and_a_matching_release() {
        let mut e = Evidence {
            reports: 4,
            peak: 1,
            ..Evidence::default()
        };
        for (kind, x) in [(DOWN, 5), (MOVE, 35), (MOVE, 80), (UP, 80)] {
            assert!(e.sent.push(kind, Point(x, 10)));
        }
        assert!(!e.qt.delivered([2, 0, 5, 10]));
        assert!(!e.qt.delivered([2, 1, 854, 10]));
        assert!(e.qt.delivered([2, 1, 5, 10]));
        assert!(e.qt.delivered([5, 1, 80, 10]));
        assert!(!e.complete());
        assert!(e.qt.delivered([3, 1, 80, 10]));
        assert!(e.complete());
        assert_eq!(e.compare(), (0, 75));
        e.qt.strokes[0][1] = Point(79, 10);
        assert!(e.complete());
        e.qt.strokes[0][1] = Point(78, 10);
        assert!(!e.complete());
    }
}

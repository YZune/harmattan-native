// SPDX-License-Identifier: GPL-2.0-or-later
use super::contacts::{Contacts, LIMIT};
use super::touch::{
    BOTTOM, DOWN, FORWARD, H, IDLE, IGNORED, MARGIN, MOVE, NONE, TOP, Touch, UP, W, landscape,
};

fn point(c: &mut Contacts, slot: i32, id: i32, x: i32, y: i32) {
    assert!(c.select(slot));
    c.tracking_id(id);
    let p = &mut c.slot[slot as usize];
    (p.x, p.y) = (x, y);
}

fn lift(c: &mut Contacts, slot: i32) {
    assert!(c.select(slot));
    c.tracking_id(-1);
}

#[test]
fn letterbox_clips_only_the_first_press_and_keeps_the_actual_position() {
    let mut t = Touch::default();
    for (margin, edge, actual) in [(0, TOP, TOP + 100), (H - 1, BOTTOM, BOTTOM - 100)] {
        assert_eq!(t.track(41, margin, true).kind, NONE);
        assert_eq!(t.state, MARGIN);
        let a = t.track(51, actual, true);
        assert_eq!((a.kind, a.x, a.y), (DOWN, 51, edge));
        assert_eq!(t.track(51, actual, true).kind, NONE);
        let a = t.lift();
        assert_eq!((a.kind, a.x, a.y, t.state), (UP, 51, actual, IDLE));
        assert_eq!(t.track(41, margin, false).kind, NONE);
        assert_eq!(t.track(51, actual, false).kind, NONE);
        assert_eq!(t.lift().kind, NONE);
    }
}

#[test]
fn extreme_axes_cannot_start_or_resume_an_invalid_stroke() {
    let mut t = Touch::default();
    for (x, y) in [(i32::MIN, TOP), (W, TOP), (0, -1), (0, i32::MAX)] {
        assert_eq!(t.track(x, y, true).kind, NONE);
        assert_eq!(t.state, IGNORED);
        assert_eq!(t.track(1, TOP, true).kind, NONE);
        assert_eq!(t.lift().kind, NONE);
        assert_eq!(t.track(0, BOTTOM, true).kind, DOWN);
        let up = t.track(x, y, true);
        assert_eq!((up.kind, up.x, up.y), (UP, 0, BOTTOM));
        assert_eq!(t.lift().kind, NONE);
    }
    assert_eq!(landscape(0, TOP), (0, 479));
    assert_eq!(landscape(W - 1, BOTTOM), (853, 0));
}

#[test]
fn every_subset_of_six_keeps_its_ids_and_reserves_departures_for_one_report() {
    // Bring in new fingers as old ones lift. No free ID until the next
    // report, and a refused slot cannot silently come back while held.
    for mask in 0..(1 << LIMIT) {
        let mut c = Contacts::new(32, 31).unwrap();
        let mut t = Touch::default();
        for i in (0..LIMIT as i32).rev() {
            point(&mut c, i, 4000 + i, i, TOP);
        }
        assert_eq!(c.panel(&mut t, true, true).kind, DOWN);
        for i in 0..LIMIT as i32 {
            if mask & (1 << i) == 0 {
                lift(&mut c, i);
            }
        }
        point(&mut c, 31, i32::MAX, 99, BOTTOM);
        let a = c.panel(&mut t, true, true);
        if mask == 0 {
            assert_eq!((a.kind, t.state), (UP, IGNORED));
            assert_eq!(c.panel(&mut t, true, true).kind, NONE);
            continue;
        }
        assert_eq!(a.kind, MOVE);
        c.panel(&mut t, true, true);
        let expected: Vec<_> = (0..LIMIT as i32).filter(|i| mask & (1 << i) != 0).collect();
        assert_eq!(c.live as usize, expected.len());
        for (&id, p) in expected.iter().zip(&c.active) {
            assert_eq!((p.slot, p.id), (id, id));
        }
        if expected.len() < LIMIT {
            // Same slot, new tracking ID. Take the lowest available ID.
            point(&mut c, 31, 101, 100, BOTTOM);
            assert_eq!(c.panel(&mut t, true, true).kind, MOVE);
            let new = c.active[expected.len()];
            assert_eq!(
                (new.slot, new.id),
                (31, (mask as u32).trailing_ones() as i32)
            );
        }
    }
}

#[test]
fn subsequent_margin_slots_do_not_steal_a_stationary_primary() {
    let mut c = Contacts::new(32, 31).unwrap();
    let mut t = Touch::default();
    point(&mut c, 31, 5, 60, TOP);
    assert_eq!(c.panel(&mut t, true, true).kind, DOWN);
    point(&mut c, 0, 6, 12, 0);
    assert_eq!(c.panel(&mut t, true, true).kind, NONE);
    point(&mut c, 0, 6, 12, TOP + 1);
    assert_eq!(c.panel(&mut t, true, true).kind, NONE);
    assert_eq!((t.state, c.live, c.active[0].slot), (FORWARD, 1, 31));
    lift(&mut c, 31);
    assert_eq!(c.panel(&mut t, true, true).kind, UP);
    assert_eq!(c.panel(&mut t, true, true).kind, NONE);
    lift(&mut c, 0);
    c.panel(&mut t, true, true);
    assert_eq!(t.state, IDLE);
}

#[test]
fn overlapping_standby_tap_cancels_even_within_one_report() {
    let mut c = Contacts::new(10, 8).unwrap();
    let mut t = Touch::default();
    point(&mut c, 8, 3, 100, TOP);
    assert_eq!(c.single(&mut t, true, true).kind, DOWN);
    point(&mut c, 3, 4, 200, TOP);
    lift(&mut c, 3);
    assert_eq!(c.single(&mut t, true, true).kind, UP);
    assert_eq!(t.state, IGNORED);
    assert_eq!(c.single(&mut t, true, true).kind, NONE);
    lift(&mut c, 8);
    assert_eq!(c.single(&mut t, true, true).kind, NONE);
    assert_eq!(t.state, IDLE);
    assert!(c.select(8));
    c.tracking_id(5);
    let a = c.single(&mut t, true, true);
    assert_eq!((a.kind, a.x, a.y), (DOWN, 100, TOP));
}

#[test]
fn pixel_centres_and_edge_contacts_agree_in_every_column() {
    // Compute the reference in floating point, independently of the integer scaler.
    let rows = (W as f64 * 854.0 / 480.0).round() as i32;
    let first = (H - rows) / 2;
    let last = first + rows - 1;
    assert_eq!((TOP, BOTTOM), (first, last));
    for x in 0..W {
        let sy = 479 - ((x as f64 + 0.5) * 480.0 / W as f64).floor() as i32;
        for (edge, dir, sx) in [(first, 1, 0), (last, -1, 853)] {
            assert_eq!(landscape(x, edge), (sx, sy));
            let margin = edge - dir;
            if !(0..H).contains(&margin) {
                continue;
            }
            let mut t = Touch::default();
            assert_eq!(t.track(x, margin, true).kind, NONE);
            let a = t.track(x, edge + dir, true);
            assert_eq!((a.kind, a.x, a.y), (DOWN, x, edge));
            let b = t.follow_up(a).unwrap();
            assert_eq!((b.kind, b.x, b.y), (MOVE, x, edge + dir));
            assert_eq!(t.track(x, margin, true).kind, UP);
            assert_eq!(t.lift().kind, NONE);
        }
    }
    for y in first..=last {
        let sx = ((y - first) as f64 + 0.5) * 854.0 / rows as f64;
        assert_eq!(landscape(0, y).0, sx.floor() as i32);
    }
}

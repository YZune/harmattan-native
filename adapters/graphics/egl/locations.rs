// SPDX-License-Identifier: GPL-2.0-or-later
//! Attribute and uniform locations belong to a linked program in one share
//! group. Never reuse negative answers, or retain an application pointer.
#![forbid(unsafe_code)]

use alloc::vec::Vec;

const LIMIT: usize = 128;
pub const NAME: usize = 48; // includes the NUL

struct Location {
    group: u32,
    op: u32,
    program: u32,
    name: [u8; NAME],
    value: i32,
}

#[derive(Default)]
pub struct Locations(Vec<Location>);

impl Locations {
    pub fn query(
        &mut self,
        group: u32,
        op: u32,
        program: u32,
        name: &[u8],
        issue: impl FnOnce() -> i32,
    ) -> i32 {
        if name.len() > NAME || name.last() != Some(&0) {
            return issue();
        }
        // Including the terminator distinguishes a name from its prefix.
        if let Some(hit) = self.0.iter().find(|item| {
            item.group == group
                && item.op == op
                && item.program == program
                && &item.name[..name.len()] == name
        }) {
            return hit.value;
        }
        let value = issue();
        // Caching is optional. A full cache or allocation failure cannot
        // change the worker's reply or the application's error queue.
        if value >= 0 && self.0.len() < LIMIT && self.0.try_reserve(1).is_ok() {
            let mut copy = [0; NAME];
            copy[..name.len()].copy_from_slice(name);
            self.0.push(Location {
                group,
                op,
                program,
                name: copy,
                value,
            });
        }
        value
    }

    pub fn forget(&mut self, group: u32, program: Option<u32>) {
        self.0
            .retain(|item| item.group != group || program.is_some_and(|p| item.program != p));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys_include_group_operation_program_and_the_complete_name() {
        let mut cache = Locations::default();
        for (i, (group, op, program, name)) in [
            (1, 6, 3, &b"color\0"[..]),
            (1, 6, 3, b"col\0"),
            (1, 6, 4, b"color\0"),
            (1, 7, 3, b"color\0"),
            (2, 6, 3, b"color\0"),
        ]
        .into_iter()
        .enumerate()
        {
            let n = i as i32;
            assert_eq!(cache.query(group, op, program, name, || n), n);
            assert_eq!(cache.query(group, op, program, name, || panic!()), n);
        }
        cache.forget(1, Some(3));
        assert_eq!(cache.query(1, 6, 3, b"color\0", || 22), 22);
        assert_eq!(cache.query(1, 7, 3, b"color\0", || 23), 23);
        assert_eq!(cache.query(1, 6, 4, b"color\0", || panic!()), 2);
        cache.forget(1, None);
        assert_eq!(cache.query(1, 6, 4, b"color\0", || 19), 19);
        assert_eq!(cache.query(2, 6, 3, b"color\0", || panic!()), 4);
    }

    #[test]
    fn full_cache_long_names_and_failed_queries_preserve_worker_results() {
        let mut cache = Locations::default();
        let mut name = [b'x'; NAME + 1];
        name[NAME] = 0;
        for value in [10, 11] {
            assert_eq!(cache.query(1, 1, 9, &name, || value), value);
        }
        name[NAME - 1] = 0;
        for i in 0..LIMIT as u32 {
            assert_eq!(cache.query(1, 1, i, &name[..NAME], || -1), -1);
            assert_eq!(cache.query(1, 1, i, &name[..NAME], || i as i32), i as i32);
        }
        for value in [0, 8] {
            assert_eq!(cache.query(1, 1, 200, b"x\0", || value), value);
        }
        assert_eq!(cache.query(1, 1, 9, &name[..NAME], || panic!()), 9);
        cache.forget(1, Some(9));
        assert_eq!(cache.query(1, 1, 200, b"x\0", || 0), 0);
        assert_eq!(cache.query(1, 1, 200, b"x\0", || panic!()), 0);
    }
}

// SPDX-License-Identifier: GPL-2.0-or-later
//! Address shared by retail session publication and board observation.
pub fn session_address(address: &[u8]) -> bool {
    let Some(name) = address.strip_prefix(b"unix:path=/tmp/bus") else {
        return false;
    };
    name.is_empty()
        || name
            .strip_prefix(b",guid=")
            .is_some_and(|id| id.len() == 32 && id.iter().all(|v| v.is_ascii_hexdigit()))
}

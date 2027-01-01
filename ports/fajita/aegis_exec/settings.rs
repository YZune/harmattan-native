// SPDX-License-Identifier: GPL-2.0-or-later
//! The locked aegis-session job clears then writes exactly these five rows.
//! The shell consumes only fixed strings, never bytes supplied by a caller.
const ROWS: [(&[u8], &[u8]); 5] = [
    (b"TMPDIR=/var/tmp\n", b"export TMPDIR=/var/tmp ;\n"),
    (
        b"MALLOC_TRIM_THRESHOLD_=8192\n",
        b"export MALLOC_TRIM_THRESHOLD_=8192 ;\n",
    ),
    (
        b"MALLOC_MMAP_THRESHOLD_=32768\n",
        b"export MALLOC_MMAP_THRESHOLD_=32768 ;\n",
    ),
    (b"ulimit.stack_size=2048\n", b"ulimit -s 2048 ;\n"),
    (b"ulimit.max_memory_size=180224\n", b"ulimit -m 180224 ;\n"),
];

fn count(mut data: &[u8]) -> Option<usize> {
    for (i, (row, _)) in ROWS.iter().enumerate() {
        if data.is_empty() {
            return Some(i);
        }
        data = data.strip_prefix(*row)?;
    }
    data.is_empty().then_some(ROWS.len())
}

#[cfg(not(test))]
unsafe extern "C" {
    fn getuid() -> u32;
    fn geteuid() -> u32;
    fn aegis_settings_open(modify: i32, create: i32) -> i32;
    fn aegis_settings_lock(fd: i32) -> i32;
    fn aegis_settings_stat(fd: i32, fields: *mut u64) -> i32;
    fn aegis_settings_mode(fd: i32, mode: u32) -> i32;
    fn aegis_settings_truncate(fd: i32) -> i32;
    fn read(fd: i32, data: *mut u8, len: usize) -> isize;
    fn write(fd: i32, data: *const u8, len: usize) -> isize;
    fn close(fd: i32) -> i32;
}

#[cfg(not(test))]
fn transfer(fd: i32, created: bool, args: &[&[u8]]) -> bool {
    let mut fields = [0; 5];
    if unsafe { aegis_settings_stat(fd, fields.as_mut_ptr()) } != 0 {
        return false;
    }
    let [mode, uid, gid, links, size] = fields;
    if uid != 0 || gid != 0 || links != 1 {
        return false;
    }
    if created {
        return size == 0
            && matches!(mode, 0o100600 | 0o100644)
            && unsafe { aegis_settings_mode(fd, 0o644) } == 0;
    }
    if mode != 0o100644 {
        return false;
    }
    if args == [b"--clear"] {
        return unsafe { aegis_settings_truncate(fd) } == 0;
    }

    // Writers append one checked row under an exclusive lock. Readers
    // take the size observed at open, so a concurrent append cannot add
    // settings to that snapshot. A torn or invalid row fails closed.
    let mut bytes = [0; 160];
    if size >= bytes.len() as u64
        || unsafe { read(fd, bytes.as_mut_ptr(), size as usize) } != size as isize
    {
        return false;
    }
    let Some(n) = count(&bytes[..size as usize]) else {
        return false;
    };
    let put =
        |out, data: &[u8]| unsafe { write(out, data.as_ptr(), data.len()) == data.len() as isize };
    if let [b"--set", value] = args {
        return ROWS
            .get(n)
            .is_some_and(|(row, _)| row.strip_suffix(b"\n") == Some(*value) && put(fd, row));
    }
    // Before the fifth setter, retain the ordinary bus-only export.
    n < ROWS.len()
        || ROWS.iter().all(|(row, command)| {
            (args.len() == 1 && row.starts_with(b"ulimit.")) || put(1, command)
        })
}

#[cfg(not(test))]
pub(super) fn apply(args: &[&[u8]], job: Option<&[u8]>, published: bool) -> Option<i32> {
    let modify = match args {
        [b"--clear"] | [b"--set", _] => true,
        [b"--sh-syntax"] | [b"--sh-syntax", b"--with-ulimit"] => false,
        _ => return None,
    };
    if modify
        && (published
            || job != Some(b"aegis-session")
            || unsafe { getuid() != 0 || geteuid() != 0 })
    {
        return Some(126);
    }
    const ENOENT: i32 = 2;
    const EEXIST: i32 = 17;
    let mut created = args == [b"--clear"];
    let mut fd = unsafe { aegis_settings_open(i32::from(modify), i32::from(created)) };
    if created && fd == -EEXIST {
        created = false;
        fd = unsafe { aegis_settings_open(1, 0) };
    }
    if fd == -ENOENT && !modify {
        return None;
    }
    if fd < 0 {
        return Some(126);
    }
    let ok = (!modify || unsafe { aegis_settings_lock(fd) } == 0) && transfer(fd, created, args);
    if unsafe { close(fd) } != 0 || !ok {
        return Some(126);
    }
    // A reader still needs the independently validated session bus export.
    modify.then_some(0)
}

#[test]
fn only_complete_ordered_retail_rows() {
    let mut data = Vec::new();
    for (i, (row, _)) in ROWS.iter().enumerate() {
        assert_eq!(count(&data), Some(i));
        data.extend_from_slice(row);
        assert_eq!(count(&data[..data.len() - 1]), None);
    }
    assert_eq!(count(&data), Some(ROWS.len()));
    assert_eq!(count(ROWS[1].0), None);
    for bad in [b"\n".as_slice(), ROWS[0].0, b"HOME=/tmp\n", b"\0"] {
        assert_eq!(count(&[&data[..], bad].concat()), None);
    }
}

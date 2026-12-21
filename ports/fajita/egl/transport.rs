// SPDX-License-Identifier: GPL-2.0-or-later
//! One synchronous shared mapping per ARM32 adapter. The GL mutex covers
//! the whole exchange. The native callbacks never re-enter this store.
use super::{packet, reply};
use core::{mem, ptr};

const CHANNEL_BYTES: usize = size_of::<Header>() + (reply::CAPACITY + packet::BATCH) as usize;

#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub struct Targets {
    context: u32,
    draw: u32,
    read: u32,
}

// Only the prefix is accessed here. The two arrays follow it on the wire.
#[repr(C)]
#[derive(Default)]
pub struct Header {
    result: u32,
    length: u32,
    targets: Targets,
    failure: u32,
}

#[repr(C)]
pub struct Io {
    socket: Option<extern "C" fn() -> i32>,
    acquire: extern "C" fn(i32) -> i32,
    map: extern "C" fn(i32, usize) -> *mut Header,
    close: extern "C" fn(i32) -> i32,
    unmap: extern "C" fn(*mut Header, usize),
    exchange: extern "C" fn(i32, u32) -> u32,
}

#[repr(C)]
#[derive(Default)]
struct Batch {
    owner: usize, // TLS identity only. Never dereferenced or sent to the worker.
    used: u32,
    targets: Targets,
}

#[repr(C)]
#[derive(Default)]
pub struct Transport {
    mapping: *mut Header,
    socket: i32, // Negative on a live channel means borrowed fd 0.
    segment: i32,
    batch: Batch,
}

const _: () = {
    assert!(size_of::<Header>() == 24);
    assert!(size_of::<Transport>() == 2 * size_of::<usize>() + 24);
};

impl Transport {
    fn submit(&mut self, io: &Io) -> Option<u32> {
        let bytes = self.batch.used;
        if bytes == 0 {
            return Some(0);
        }
        // SAFETY: open obtained the full mapping and close clears the batch.
        // The client owns the header until it sends the byte count.
        unsafe { (*self.mapping).targets = self.batch.targets };
        if (io.exchange)(self.socket.max(0), bytes) != bytes {
            return None;
        }
        // SAFETY: only the matching acknowledgement transfers ownership back.
        let (length, result) = unsafe { ((*self.mapping).length, (*self.mapping).result) };
        if length > reply::CAPACITY {
            return None;
        }
        self.batch = Batch::default();
        Some(result)
    }
}

/// # Safety
/// The zero-initialized store is private to this adapter. acquire returns
/// an owned fd or -1. map returns a writable mapping of the requested size
/// or null. Other callbacks operate on those same resources synchronously.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_open(t: &mut Transport, io: &Io) -> bool {
    if !t.mapping.is_null() {
        return true;
    }
    let socket = match io.socket {
        Some(create) => {
            let fd = create();
            if fd < 0 {
                return false;
            }
            fd
        }
        None => -1,
    };
    let ram = (io.acquire)(socket.max(0));
    let mapping = if ram >= 3 {
        (io.map)(ram, CHANNEL_BYTES)
    } else {
        ptr::null_mut()
    };
    if ram >= 0 {
        (io.close)(ram);
    }
    if mapping.is_null() {
        if socket >= 0 {
            (io.close)(socket);
        }
        return false;
    }
    *t = Transport {
        mapping,
        socket,
        segment: -1,
        batch: Batch::default(),
    };
    true
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_close(t: &mut Transport, io: &Io) {
    let old = mem::take(t);
    if !old.mapping.is_null() {
        if old.socket >= 0 {
            (io.close)(old.socket);
        }
        (io.unmap)(old.mapping, CHANNEL_BYTES);
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_start(t: &mut Transport, io: &Io, result: u32) -> i32 {
    // The worker sends the SysV segment id plus one, reserving zero for failure.
    if !t.mapping.is_null() && (1..=i32::MAX as u32 + 1).contains(&result) {
        t.segment = (result - 1) as i32;
        t.segment
    } else {
        fgl_close(t, io);
        -1
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_reserve(
    t: &mut Transport,
    io: &Io,
    owner: usize,
    targets: Targets,
    bytes: u32,
) -> i32 {
    if t.mapping.is_null() || owner == 0 {
        return -1;
    }
    let batch = &t.batch;
    let same = batch.owner == owner && batch.targets == targets;
    let Some(place) = packet::record(if same { batch.used } else { 0 }, bytes) else {
        return -1;
    };
    if place.offset == 0 && batch.used != 0 && t.submit(io).is_none() {
        return -2;
    }
    t.batch = Batch {
        owner,
        targets,
        used: place.end,
    };
    place.offset as i32
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_submit(t: &mut Transport, io: &Io, owner: usize, result: &mut u32) -> bool {
    // A thread destructor must not flush another thread's batch.
    if owner != 0 && owner != t.batch.owner {
        *result = 0;
        return true;
    }
    match t.submit(io) {
        Some(value) => {
            *result = value;
            true
        }
        None => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    extern "C" fn ack(_: i32, n: u32) -> u32 {
        n
    }
    extern "C" fn wrong_ack(_: i32, n: u32) -> u32 {
        n - 1
    }
    extern "C" fn reject(_: i32) -> i32 {
        -1
    }
    extern "C" fn no_map(_: i32, _: usize) -> *mut Header {
        ptr::null_mut()
    }
    extern "C" fn ignore(_: *mut Header, _: usize) {}

    const IO: Io = Io {
        socket: None,
        acquire: reject,
        map: no_map,
        close: reject,
        unmap: ignore,
        exchange: ack,
    };

    const FIRST: Targets = Targets {
        context: 9,
        draw: 2,
        read: 5,
    };

    fn transport(header: *mut Header) -> Transport {
        Transport {
            mapping: header,
            socket: -1,
            ..Transport::default()
        }
    }

    #[test]
    fn rollover_uses_the_old_owner_and_binding() {
        let mut h = Header {
            result: u32::MAX,
            ..Header::default()
        };
        let mut t = transport(&mut h);
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, 1), 0);
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, 0), 52);
        let next = Targets { read: 7, ..FIRST };
        assert_eq!(fgl_reserve(&mut t, &IO, 1, next, 0), 0);
        assert!(h.targets == FIRST);
        assert_eq!(fgl_reserve(&mut t, &IO, 2, FIRST, 8), 0);
        assert!(h.targets == next);
        let mut result = 99;
        assert!(fgl_submit(&mut t, &IO, 1, &mut result));
        assert_eq!((result, t.batch.used), (0, 56));
        assert!(fgl_submit(&mut t, &IO, 2, &mut result));
        assert_eq!((result, t.batch.owner, t.batch.used), (u32::MAX, 0, 0));
        assert!(h.targets == FIRST);
        assert!(fgl_submit(&mut t, &IO, 0, &mut result));
        assert_eq!(result, 0);
    }

    #[test]
    fn invalid_requests_do_not_submit_a_full_batch() {
        let mut h = Header::default();
        let mut t = transport(&mut h);
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, packet::MAX_DATA), 0);
        assert_eq!(fgl_reserve(&mut t, &IO, 2, FIRST, packet::MAX_DATA + 1), -1);
        assert_eq!(fgl_reserve(&mut t, &IO, 0, FIRST, 0), -1);
        assert_eq!(t.batch.used, packet::BATCH);
        assert_eq!(h.targets.context, 0);
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, 0), 0);
        assert!(h.targets == FIRST);
        assert_eq!(t.batch.used, packet::HEADER);
    }

    #[test]
    fn mismatched_ack_cannot_reassign_the_mapping() {
        let mut h = Header::default();
        let mut t = transport(&mut h);
        let broken = Io {
            exchange: wrong_ack,
            ..IO
        };
        assert_eq!(fgl_reserve(&mut t, &broken, 1, FIRST, 5), 0);
        assert_eq!(fgl_reserve(&mut t, &broken, 2, FIRST, 0), -2);
        assert_eq!((t.batch.owner, t.batch.used), (1, 56));
        fgl_close(&mut t, &broken);
        assert_eq!(fgl_reserve(&mut t, &IO, 2, FIRST, 0), -1);
    }

    #[test]
    fn oversized_reply_is_terminal() {
        let mut h = Header {
            result: 42,
            length: reply::CAPACITY,
            ..Header::default()
        };
        let mut t = transport(&mut h);
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, 0), 0);
        assert_eq!(t.submit(&IO), Some(42));
        let mut oversized = Header {
            length: reply::CAPACITY + 1,
            ..h
        };
        let mut t = transport(&mut oversized);
        let mut result = 7;
        assert_eq!(fgl_reserve(&mut t, &IO, 1, FIRST, 0), 0);
        assert!(!fgl_submit(&mut t, &IO, 0, &mut result));
        assert_eq!(result, 7);
    }

    #[test]
    fn start_requires_a_nonnegative_sysv_segment() {
        for (id, expected) in [
            (0, -1),
            (1, 0),
            (0x80000000, i32::MAX),
            (0x80000001, -1),
            (u32::MAX, -1),
        ] {
            let mut h = Header::default();
            let mut t = transport(&mut h);
            assert_eq!(fgl_start(&mut t, &IO, id), expected);
            assert_eq!(t.mapping.is_null(), expected < 0);
        }
    }
}

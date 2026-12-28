// SPDX-License-Identifier: GPL-2.0-or-later
//! Deliver the player's blocked SIGTERM on the same GLib context as the
//! GStreamer bus. A pending signal stays readable across callback return.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

use core::ffi::{c_int, c_uint, c_void};
use core::ptr::null_mut;

type Channel = *mut c_void;
type Watch = unsafe extern "C" fn(Channel, c_uint, *mut c_void) -> c_int;
const INPUT: c_uint = 1; // G_IO_IN

unsafe extern "C" {
    fn g_io_channel_unix_new(fd: c_int) -> Channel;
    fn g_io_channel_unix_get_fd(channel: Channel) -> c_int;
    fn g_io_channel_set_close_on_unref(channel: Channel, close: c_int);
    fn g_io_channel_unref(channel: Channel);
    fn g_io_add_watch(
        channel: Channel,
        condition: c_uint,
        callback: Watch,
        data: *mut c_void,
    ) -> c_uint;
    fn close(fd: c_int) -> c_int;
    fn mpi_stop_fd() -> c_int;
    fn mpi_take_stop(fd: c_int) -> c_int;
    fn mpi_finish();
}

unsafe extern "C" fn dispatch(channel: Channel, condition: c_uint, _: *mut c_void) -> c_int {
    // GLib retains the channel until this one-shot source is removed.
    if condition == INPUT && unsafe { mpi_take_stop(g_io_channel_unix_get_fd(channel)) } == 1 {
        // The pinned handler sets playbin2 to NULL, releases it and exits.
        unsafe { mpi_finish() };
    }
    0
}

#[unsafe(no_mangle)]
pub extern "C" fn mpi_watch_stop() -> c_int {
    // The signalfd is new and belongs solely to this watch.
    let fd = unsafe { mpi_stop_fd() };
    if fd < 0 {
        return 0;
    }
    let channel = unsafe { g_io_channel_unix_new(fd) };
    if channel.is_null() {
        unsafe { close(fd) };
        return 0;
    }
    // Transfer ownership to the source. On registration failure the last
    // unref here also releases the descriptor.
    unsafe {
        g_io_channel_set_close_on_unref(channel, 1);
        let id = g_io_add_watch(channel, INPUT, dispatch, null_mut());
        g_io_channel_unref(channel);
        (id != 0) as c_int
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::os::fd::{FromRawFd, IntoRawFd};
    use std::os::unix::net::UnixStream;
    use std::sync::atomic::{AtomicI32, AtomicU32, Ordering::SeqCst};

    static FD: AtomicI32 = AtomicI32::new(-1);
    static STOPS: AtomicU32 = AtomicU32::new(0);

    unsafe extern "C" {
        fn g_main_context_iteration(context: *mut c_void, block: c_int) -> c_int;
    }

    #[unsafe(export_name = "mpi_stop_fd")]
    extern "C" fn open() -> c_int {
        FD.swap(-1, SeqCst)
    }

    #[unsafe(export_name = "mpi_take_stop")]
    unsafe extern "C" fn take(fd: c_int) -> c_int {
        let mut socket = core::mem::ManuallyDrop::new(unsafe { UnixStream::from_raw_fd(fd) });
        let mut byte = [0];
        (socket.read(&mut byte).ok() == Some(1) && byte[0] == 15) as c_int
    }

    #[unsafe(export_name = "mpi_finish")]
    extern "C" fn finish() {
        STOPS.fetch_add(1, SeqCst);
    }

    #[test]
    fn glib_dispatches_once_after_the_caller_returns() {
        assert_eq!(mpi_watch_stop(), 0);
        for (signal, expected) in [(0, 0), (15, 1)] {
            let (input, mut output) = UnixStream::pair().unwrap();
            FD.store(input.into_raw_fd(), SeqCst);
            assert_eq!(mpi_watch_stop(), 1);
            output.write_all(&[signal, 15]).unwrap();
            assert_eq!(STOPS.load(SeqCst), 0);
            unsafe {
                assert_ne!(g_main_context_iteration(null_mut(), 0), 0);
                g_main_context_iteration(null_mut(), 0);
            }
            assert_eq!(STOPS.load(SeqCst), expected);
            assert!(output.write_all(&[15]).is_err());
        }
    }
}

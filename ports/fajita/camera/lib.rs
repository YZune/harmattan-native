// SPDX-License-Identifier: GPL-2.0-only
//! PR1.3 GStreamer 0.10 ARMv7 adapter, loaded only by the Camera booster.
//! Use the shipped generic camera wrapper and feed its video-source from CAMSS.
#![cfg_attr(not(test), no_std)]
mod source;
use core::{
    ffi::{CStr, c_char, c_void},
    ptr::{null, null_mut},
};

type Object = *mut c_void;
type Make = unsafe extern "C" fn(*const c_char, *const c_char) -> Object;
const BYTES: usize = 848 * 480 * 2;

#[repr(C)]
struct GstBuffer {
    mini_object: [u32; 4],
    data: *mut u8,
    size: u32,
    timestamp: u64,
}
#[repr(C)]
struct Address {
    family: u16,
    path: [u8; 108],
}
unsafe extern "C" {
    fn gst_static_pad_template_get(template: Object) -> Object;
    fn gst_element_class_add_pad_template(class: Object, template: Object);
    fn gst_element_factory_find(name: *const c_char) -> Object;
    fn gst_plugin_feature_set_rank(feature: Object, rank: u32);
    fn gst_object_unref(object: Object);
    fn dlclose(lib: Object) -> i32;
    fn dlopen(name: *const c_char, flags: i32) -> Object;
    fn dlsym(lib: Object, name: *const c_char) -> Object;
    fn __errno_location() -> *mut i32;
    fn socket(domain: i32, ty: i32, proto: i32) -> i32;
    fn connect(fd: i32, addr: *const Address, len: u32) -> i32;
    fn setsockopt(fd: i32, level: i32, opt: i32, value: *const i32, len: u32) -> i32;
    fn close(fd: i32) -> i32;
    fn send(fd: i32, buf: *const u8, len: usize, flags: i32) -> isize;
    fn recv(fd: i32, buf: *mut u8, len: usize, flags: i32) -> isize;
    fn calloc(count: usize, size: usize) -> Object;
    fn free(p: Object);
    #[cfg(not(test))]
    fn abort() -> !;
    fn g_object_get(obj: Object, key: *const c_char, ...);
    fn g_object_set(obj: Object, key: *const c_char, ...);
    fn gst_caps_from_string(s: *const c_char) -> Object;
    fn gst_caps_is_equal(a: Object, b: Object) -> i32;
    fn gst_caps_unref(caps: Object);
    fn gst_buffer_new_and_alloc(bytes: u32) -> *mut GstBuffer;
    fn gst_mini_object_unref(buf: *mut GstBuffer);
    fn gst_app_src_set_caps(src: Object, caps: Object);
    fn gst_app_src_push_buffer(src: Object, buf: *mut GstBuffer) -> i32;
    fn gst_app_src_end_of_stream(src: Object) -> i32;
    fn g_signal_connect_data(
        obj: Object,
        signal: *const c_char,
        cb: *const c_void,
        data: *mut i32,
        destroy: extern "C" fn(*mut i32, Object),
        flags: i32,
    ) -> u32;
}
#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { abort() }
}

fn open() -> i32 {
    let mut addr = Address {
        family: 1,
        path: [0; 108],
    };
    addr.path[..10].copy_from_slice(b"/run/camss");
    let tv = [4i32, 0];
    unsafe {
        let fd = socket(1, 1 | 0x80000, 0);
        if fd < 0 {
            return -1;
        }
        if setsockopt(fd, 1, 20, tv.as_ptr(), 8) != 0
            || setsockopt(fd, 1, 21, tv.as_ptr(), 8) != 0
            || connect(fd, &addr, size_of::<Address>() as u32) != 0
        {
            close(fd);
            return -1;
        }
        fd
    }
}
// Stock profiles ask the N9 ISP to do colorspace conversion. Let the
// shipped camerabin2 converters negotiate it on this board instead.
extern "C" fn flags(obj: Object, _param: u32, _data: *mut i32) {
    unsafe {
        let mut flags = 0u32;
        g_object_get(
            obj,
            c"flags".as_ptr(),
            &mut flags as *mut u32,
            null::<c_char>(),
        );
        if flags != 0 {
            g_object_set(obj, c"flags".as_ptr(), 0u32, null::<c_char>());
        }
    }
}
// The original wrapper and live viewfinder share a single format.
// Hand the native frame to the image filter only after the selector.
extern "C" fn still(obj: Object, _param: u32, _data: *mut i32) {
    unsafe {
        let key = c"image-capture-caps".as_ptr();
        let mut current: Object = null_mut();
        g_object_get(obj, key, &mut current as *mut Object, null::<c_char>());
        let mode = gst_caps_from_string(NATIVE_CAPS.as_ptr());
        if !mode.is_null() {
            if current.is_null() || gst_caps_is_equal(current, mode) == 0 {
                g_object_set(obj, key, mode, null::<c_char>());
            }
            gst_caps_unref(mode);
        }
        if !current.is_null() {
            gst_caps_unref(current);
        }
    }
}
extern "C" fn noop(_: *mut i32, _: Object) {}
extern "C" fn release(fd: *mut i32, _closure: Object) {
    unsafe {
        source::cancel(null_mut(), null_mut());
        discard_photo();
        if *fd >= 0 {
            close(*fd);
        }
        free(fd.cast());
    }
}
// A signal can interrupt MSG_WAITALL after only part of a frame. Advance
// through this transaction only. EOF, timeout and other errors are final.
fn transfer(len: usize, mut io: impl FnMut(usize, usize) -> Result<usize, i32>) -> bool {
    let mut offset = 0;
    let mut interrupts = 0;
    while offset < len {
        match io(offset, len - offset) {
            Ok(n) if n != 0 && n <= len - offset => offset += n,
            Err(4) if interrupts < 8 => interrupts += 1, // EINTR
            _ => return false,
        }
    }
    true
}
fn progress(n: isize) -> Result<usize, i32> {
    if n < 0 {
        Err(unsafe { *__errno_location() })
    } else {
        Ok(n as usize)
    }
}
unsafe fn receive(fd: i32, dst: *mut u8, len: usize) -> bool {
    transfer(len, |offset, left| unsafe {
        progress(recv(fd, dst.add(offset), left, 0x100))
    })
}
#[test]
fn short_transfers_advance_without_resending_or_crossing_frames() {
    let mut chunks = [Ok(1), Err(4), Ok(2), Ok(88)].into_iter();
    let mut offsets = Vec::new();
    assert!(transfer(91, |off, n| {
        offsets.push((off, n));
        chunks.next().unwrap()
    }));
    assert_eq!(offsets, [(0, 91), (1, 90), (1, 90), (3, 88)]);
    for end in [Ok(0), Err(11), Err(32), Err(4)] {
        let mut calls = 0;
        assert!(!transfer(BYTES, |offset, _| {
            calls += 1;
            assert!(calls <= 10);
            if offset == 0 {
                Ok(128)
            } else {
                assert_eq!(offset, 128);
                end
            }
        }));
    }
}
extern "C" fn need(src: Object, _bytes: u32, fd: *mut i32) {
    // need-data runs on the appsrc streaming thread. A stalled or paused
    // consumer cannot leave the sensor running: the worker times out.
    unsafe {
        // An idle worker closes the stream after STREAMOFF. Only a new
        // need-data request may open it again. No replay on partial frames.
        if *fd >= 0 && recv(*fd, &mut 0u8, 1, 0x42) == 0 {
            close(*fd);
            *fd = -1;
        }
        if *fd < 0 {
            source::cancel(null_mut(), null_mut());
            discard_photo();
            *fd = open();
        }
        let b = gst_buffer_new_and_alloc(BYTES as u32);
        if !b.is_null() && (*b).size as usize == BYTES && !(*b).data.is_null() {
            let request = source::request();
            let packet = source::pull(request);
            if *fd >= 0
                && transfer(packet.len(), |offset, left| {
                    progress(send(*fd, packet.as_ptr().add(offset), left, 0x4000))
                })
                && receive(*fd, (*b).data, BYTES)
                && (!(2..=6).contains(&request) || receive_photo(*fd))
            {
                source::sent(request);
                gst_app_src_push_buffer(src, b);
                return;
            }
        }
        if !b.is_null() {
            gst_mini_object_unref(b);
        }
        if *fd >= 0 {
            close(*fd);
            *fd = -1;
        }
        gst_app_src_end_of_stream(src);
    }
}

#[cfg_attr(not(test), unsafe(no_mangle))]
pub unsafe extern "C" fn camera_make(name: *const c_char, id: *const c_char) -> Object {
    unsafe {
        source::factory();
        // The adapter itself links libgstreamer for its whole lifetime.
        static MAKE: core::sync::atomic::AtomicPtr<c_void> =
            core::sync::atomic::AtomicPtr::new(null_mut());
        let mut addr = MAKE.load(SeqCst);
        if addr.is_null() {
            let gst = dlopen(c"libgstreamer-0.10.so.0".as_ptr(), 5);
            if gst.is_null() {
                return null_mut();
            }
            addr = dlsym(gst, c"gst_element_factory_make".as_ptr());
            dlclose(gst);
            if addr.is_null() {
                return null_mut();
            }
            MAKE.store(addr, SeqCst);
        }
        let make: Make = core::mem::transmute(addr);
        if name.is_null() {
            return make(name, id);
        }
        match CStr::from_ptr(name).to_bytes() {
            b"camerabin2" => {
                // Both encodebins are prepared even on a still-only launch.
                // Choose CPU codecs before they enumerate the DSP factories.
                for (factory, rank) in [
                    (c"dsphdmp4venc", 0),
                    (c"dspjpegenc", 0),
                    (c"xvidenc", 512),
                    (c"jpegenc", 512),
                ] {
                    let feature = gst_element_factory_find(factory.as_ptr());
                    if !feature.is_null() {
                        gst_plugin_feature_set_rank(feature, rank);
                        gst_object_unref(feature);
                    }
                }
                let obj = make(name, id);
                if !obj.is_null() {
                    g_signal_connect_data(
                        obj,
                        c"notify::flags".as_ptr(),
                        flags as *const c_void,
                        null_mut(),
                        noop,
                        0,
                    );
                    flags(obj, 0, null_mut());
                    g_signal_connect_data(
                        obj,
                        c"notify::image-capture-caps".as_ptr(),
                        still as *const c_void,
                        null_mut(),
                        noop,
                        0,
                    );
                    still(obj, 0, null_mut());
                    if !install_photo_filter(obj) {
                        gst_object_unref(obj);
                        return null_mut();
                    }
                    g_signal_connect_data(
                        obj,
                        c"start-capture".as_ptr(),
                        source::start as *const c_void,
                        null_mut(),
                        noop,
                        0,
                    );
                    g_signal_connect_data(
                        obj,
                        c"start-capture".as_ptr(),
                        source::ready as *const c_void,
                        null_mut(),
                        noop,
                        1,
                    );
                    g_signal_connect_data(
                        obj,
                        c"stop-capture".as_ptr(),
                        source::cancel as *const c_void,
                        null_mut(),
                        noop,
                        0,
                    );
                }
                obj
            }
            b"dspipp" => make(c"identity".as_ptr(), id),
            b"camsrcbin" => {
                let wrapper = make(c"wrappercamerabinsrc".as_ptr(), id);
                source::observe(wrapper, c"imgsrc", source::image);
                source::observe(wrapper, c"vfsrc", source::view);
                wrapper
            }
            b"omapxvsink" => make(c"ximagesink".as_ptr(), id),
            b"dspjpegenc" => make(c"jpegenc".as_ptr(), id),
            b"subdevsrc2" => {
                // Supply exactly the UYVY mode required by both branches.
                let src = make(c"appsrc".as_ptr(), c"imx519".as_ptr());
                if src.is_null() {
                    return null_mut();
                }
                let caps=gst_caps_from_string(c"video/x-raw-yuv,format=(fourcc)UYVY,width=(int)848,height=(int)480,framerate=(fraction)30/1".as_ptr());
                if caps.is_null() {
                    gst_object_unref(src);
                    return null_mut();
                }
                gst_app_src_set_caps(src, caps);
                gst_caps_unref(caps);
                g_object_set(
                    src,
                    c"is-live".as_ptr(),
                    1i32,
                    c"do-timestamp".as_ptr(),
                    1i32,
                    c"format".as_ptr(),
                    3i32,
                    null::<c_char>(),
                );
                let fd = calloc(1, 4).cast::<i32>();
                if fd.is_null() {
                    gst_object_unref(src);
                    return null_mut();
                }
                *fd = -1;
                g_signal_connect_data(
                    src,
                    c"need-data".as_ptr(),
                    need as *const c_void,
                    fd,
                    release,
                    0,
                );
                source::wrap(src, id)
            }
            _ => make(name, id),
        }
    }
}

// The pinned Xvid module expects this post-PR1.3 GStreamer convenience API.
#[cfg_attr(not(test), unsafe(no_mangle))]
pub unsafe extern "C" fn gst_element_class_add_static_pad_template(class: Object, t: Object) {
    unsafe {
        gst_element_class_add_pad_template(class, gst_static_pad_template_get(t));
    }
}

// The N9 ISP used to feed the still path separately. Keep the wrapper's
// live negotiation small, then provide the same exposure at sensor size
// through camerabin2's public image-filter slot. No filename or JPEG data
// enters this adapter. The original encodebin and multifilesink own both.
const NATIVE_BYTES: usize = 4656 * 3496 * 2;
const NATIVE_CAPS: &CStr = c"video/x-raw-yuv,format=(fourcc)UYVY,width=(int)4656,height=(int)3496,\
                            framerate=(fraction)30/1,pixel-aspect-ratio=(fraction)1/1";
static PHOTO: core::sync::atomic::AtomicPtr<GstBuffer> =
    core::sync::atomic::AtomicPtr::new(null_mut());
static ACCEPTED: core::sync::atomic::AtomicU64 = core::sync::atomic::AtomicU64::new(u64::MAX);
use core::sync::atomic::Ordering::SeqCst;

unsafe extern "C" {
    fn gst_bin_new(name: *const c_char) -> Object;
    fn gst_pad_template_new(
        name: *const c_char,
        direction: i32,
        presence: i32,
        caps: Object,
    ) -> Object;
    fn gst_pad_new_from_template(t: Object, name: *const c_char) -> Object;
    fn gst_pad_set_chain_function(
        pad: Object,
        callback: extern "C" fn(Object, *mut GstBuffer) -> i32,
    );
    fn gst_pad_get_parent_element(pad: Object) -> Object;
    fn gst_pad_push(pad: Object, buffer: *mut GstBuffer) -> i32;
    fn gst_pad_set_caps(pad: Object, caps: Object) -> i32;
    fn gst_buffer_set_caps(buffer: *mut GstBuffer, caps: Object);
    fn gst_object_ref_sink(obj: Object) -> Object;
}
fn discard_photo() {
    ACCEPTED.store(u64::MAX, SeqCst);
    let old = PHOTO.swap(null_mut(), SeqCst);
    if !old.is_null() {
        unsafe { gst_mini_object_unref(old) }
    }
}

fn receive_photo(fd: i32) -> bool {
    discard_photo();
    unsafe {
        let photo = gst_buffer_new_and_alloc(NATIVE_BYTES as u32);
        if photo.is_null() {
            return false;
        }
        if (*photo).size as usize != NATIVE_BYTES
            || (*photo).data.is_null()
            || !receive(fd, (*photo).data, NATIVE_BYTES)
        {
            gst_mini_object_unref(photo);
            return false;
        }
        PHOTO.store(photo, SeqCst);
    }
    true
}

extern "C" fn deliver(pad: Object, frame: *mut GstBuffer) -> i32 {
    unsafe {
        let stamp = (*frame).timestamp;
        gst_mini_object_unref(frame);
        if stamp == u64::MAX || ACCEPTED.swap(u64::MAX, SeqCst) != stamp {
            return -5;
        }
        let photo = PHOTO.swap(null_mut(), SeqCst);
        if photo.is_null() {
            return -5;
        }
        let parent = gst_pad_get_parent_element(pad);
        if parent.is_null() {
            gst_mini_object_unref(photo);
            return -5;
        }
        let out = source::gst_element_get_static_pad(parent, c"src".as_ptr());
        gst_object_unref(parent);
        let caps = gst_caps_from_string(NATIVE_CAPS.as_ptr());
        let result = if out.is_null() || caps.is_null() || gst_pad_set_caps(out, caps) == 0 {
            gst_mini_object_unref(photo);
            -4
        } else {
            (*photo).timestamp = stamp;
            gst_buffer_set_caps(photo, caps);
            // The downstream pad takes ownership. Sample this exact buffer
            // first, then acknowledge only after a successful handoff.
            let data = core::slice::from_raw_parts((*photo).data, NATIVE_BYTES);
            let samples = data[1..].iter().step_by(32);
            let y = samples.clone().map(|v| *v as u32).sum::<u32>() / samples.count() as u32;
            let code = gst_pad_push(out, photo);
            if code == 0 {
                source::delivered(y);
            }
            code
        };
        if !caps.is_null() {
            gst_caps_unref(caps);
        }
        if !out.is_null() {
            gst_object_unref(out);
        }
        result
    }
}

// libqcamera resets its optional image filter when applying the scene
// profile. The board's photo handoff must survive those transitions.
extern "C" fn ensure_filter(camera: Object, _: Object, ptr: *mut i32) {
    unsafe {
        let mut current: Object = null_mut();
        g_object_get(
            camera,
            c"image-filter".as_ptr(),
            &mut current as *mut Object,
            null::<c_char>(),
        );
        if current != ptr.cast() {
            g_object_set(camera, c"image-filter".as_ptr(), ptr, null::<c_char>());
        }
        if !current.is_null() {
            gst_object_unref(current);
        }
    }
}
extern "C" fn release_filter(ptr: *mut i32, _: Object) {
    unsafe { gst_object_unref(ptr.cast()) }
}
fn install_photo_filter(camera: Object) -> bool {
    unsafe {
        let filter = gst_bin_new(c"imx519-still".as_ptr());
        if filter.is_null() {
            return false;
        }
        gst_object_ref_sink(filter);
        for (name, dir, caps) in [
            (c"src", 1, NATIVE_CAPS),
            (
                c"sink",
                2,
                c"video/x-raw-yuv,format=(fourcc)UYVY,width=(int)848,height=(int)480",
            ),
        ] {
            let fmt = gst_caps_from_string(caps.as_ptr());
            if fmt.is_null() {
                gst_object_unref(filter);
                return false;
            }
            let t = gst_pad_template_new(name.as_ptr(), dir, 0, fmt);
            if t.is_null() {
                gst_object_unref(filter);
                return false;
            }
            gst_object_ref_sink(t);
            let pad = gst_pad_new_from_template(t, name.as_ptr());
            gst_object_unref(t);
            if pad.is_null() {
                gst_object_unref(filter);
                return false;
            }
            if dir == 2 {
                gst_pad_set_chain_function(pad, deliver);
            }
            if source::gst_element_add_pad(filter, pad) == 0 {
                gst_object_unref(pad);
                gst_object_unref(filter);
                return false;
            }
        }
        g_signal_connect_data(
            camera,
            c"notify::image-filter".as_ptr(),
            ensure_filter as *const c_void,
            filter.cast(),
            release_filter,
            0,
        );
        ensure_filter(camera, null_mut(), filter.cast());
    }
    true
}

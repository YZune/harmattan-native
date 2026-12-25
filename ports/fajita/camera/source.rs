// SPDX-License-Identifier: GPL-2.0-only
//! Expose PR1.3's flash-mode on the board video source. Camera has a
//! single active sensor and appsrc streaming thread in this RAM profile.
use super::{GstBuffer, Object, c_char, g_object_get, gst_object_unref, null, null_mut};
use core::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering::SeqCst};

// Keep the booster load, factory setup and first streaming pull on
// GStreamer's monotonic clock. Do not start hardware from the loader.
static LOADED: AtomicU64 = AtomicU64::new(0);
static FACTORY: AtomicU64 = AtomicU64::new(0);

#[cfg(not(test))]
#[used]
#[unsafe(link_section = ".init_array")]
static INIT: extern "C" fn() = {
    extern "C" fn loaded() {
        LOADED.store(unsafe { gst_util_get_timestamp() }, SeqCst);
    }
    loaded
};
pub fn factory() {
    if FACTORY.load(SeqCst) == 0 {
        let _ = FACTORY.compare_exchange(0, unsafe { gst_util_get_timestamp() }, SeqCst, SeqCst);
    }
}

static MODE: AtomicU32 = AtomicU32::new(0);
static REQUEST: AtomicU32 = AtomicU32::new(1);
static STILL: AtomicU32 = AtomicU32::new(0);
static STAMP: AtomicU64 = AtomicU64::new(u64::MAX);
static SWITCHING: AtomicU32 = AtomicU32::new(0);
static HELD: AtomicU32 = AtomicU32::new(0);
static PREVIEW: AtomicU64 = AtomicU64::new(u64::MAX);
static VIEW_NS: AtomicU64 = AtomicU64::new(0);
// Keep a short history across the asynchronous stock viewfinder queue.
// Several buffers may reach the sink between consecutive appsrc pulls.
struct Observation {
    timestamp: AtomicU64,
    arrival: AtomicU64,
}
static FORWARDED: [Observation; 8] = [const {
    Observation {
        timestamp: AtomicU64::new(u64::MAX),
        arrival: AtomicU64::new(0),
    }
}; 8];
static NEXT: AtomicU32 = AtomicU32::new(0);
static OBSERVED: AtomicBool = AtomicBool::new(false);
static ACK: AtomicU32 = AtomicU32::new(0);

// Public prefixes from the ARM32 GObject ABI. Query both allocation
// sizes from the installed GstBin instead of copying GstBinClass.
#[repr(C)]
#[derive(Default)]
struct Query {
    ty: u32,
    name: *const c_char,
    class_size: u32,
    instance_size: u32,
}
type Access = extern "C" fn(Object, u32, Object, Object);
#[repr(C)]
struct Class {
    ty: u32,
    properties: Object,
    constructor: Object,
    set: Option<Access>,
    get: Option<Access>,
}
type Probe = extern "C" fn(Object, *mut GstBuffer, Object) -> i32;
unsafe extern "C" {
    fn gst_object_get_parent(obj: Object) -> Object;
    fn gst_util_get_timestamp() -> u64;
    fn gst_bin_get_type() -> u32;
    fn gst_flash_mode_get_type() -> u32;
    fn g_type_query(ty: u32, query: *mut Query);
    fn g_type_from_name(name: *const c_char) -> u32;
    fn g_type_register_static_simple(
        parent: u32,
        name: *const c_char,
        size: u32,
        init: extern "C" fn(*mut Class, Object),
        instance: u32,
        ctor: Object,
        flags: u32,
    ) -> u32;
    fn g_object_new(ty: u32, key: *const c_char, ...) -> Object;
    fn g_object_class_install_property(class: *mut Class, id: u32, pspec: Object);
    fn g_param_spec_enum(
        key: *const c_char,
        nick: *const c_char,
        desc: *const c_char,
        ty: u32,
        value: i32,
        flags: u32,
    ) -> Object;
    fn g_value_get_enum(value: Object) -> i32;
    fn g_value_set_enum(value: Object, mode: i32);
    fn gst_bin_add(bin: Object, element: Object) -> i32;
    pub(super) fn gst_element_get_static_pad(element: Object, name: *const c_char) -> Object;
    fn gst_ghost_pad_new(name: *const c_char, target: Object) -> Object;
    pub(super) fn gst_element_add_pad(element: Object, pad: Object) -> i32;
    fn gst_pad_add_buffer_probe(pad: Object, cb: Probe, data: Object) -> u32;
}

extern "C" fn set(_: Object, _: u32, value: Object, _: Object) {
    MODE.store(unsafe { g_value_get_enum(value) } as u32, SeqCst);
}
extern "C" fn get(_: Object, _: u32, value: Object, _: Object) {
    unsafe {
        g_value_set_enum(value, MODE.load(SeqCst) as i32);
    }
}
extern "C" fn class_init(class: *mut Class, _: Object) {
    let key = c"flash-mode".as_ptr();
    unsafe {
        (*class).set = Some(set);
        (*class).get = Some(get);
        let spec = g_param_spec_enum(key, key, key, gst_flash_mode_get_type(), 0, 3);
        g_object_class_install_property(class, 1, spec);
    }
}

pub fn wrap(inner: Object, id: *const c_char) -> Object {
    OBSERVED.store(false, SeqCst);
    unsafe {
        let name = c"FajitaCameraSource".as_ptr();
        let mut ty = g_type_from_name(name);
        if ty == 0 {
            let parent = gst_bin_get_type();
            let mut query = Query::default();
            g_type_query(parent, &mut query);
            ty = g_type_register_static_simple(
                parent,
                name,
                query.class_size,
                class_init,
                query.instance_size,
                null_mut(),
                0,
            );
        }
        let bin = g_object_new(ty, c"name".as_ptr(), id, null::<c_char>());
        if bin.is_null() || gst_bin_add(bin, inner) == 0 {
            gst_object_unref(inner);
            if !bin.is_null() {
                gst_object_unref(bin);
            }
            return null_mut();
        }
        let pad = gst_element_get_static_pad(inner, c"src".as_ptr());
        if !pad.is_null() {
            let ghost = gst_ghost_pad_new(c"src".as_ptr(), pad);
            gst_object_unref(pad);
            if !ghost.is_null() {
                if gst_element_add_pad(bin, ghost) != 0 {
                    observe(bin, c"src", output);
                    return bin;
                }
                gst_object_unref(ghost);
            }
        }
        gst_object_unref(bin);
        null_mut()
    }
}

pub extern "C" fn start(bin: Object, _: Object) {
    let mut mode = 0u32;
    let mut idle = 0i32;
    unsafe {
        g_object_get(
            bin,
            c"mode".as_ptr(),
            &mut mode as *mut u32,
            c"idle".as_ptr(),
            &mut idle as *mut i32,
            null::<c_char>(),
        );
    }
    if mode == 1 && idle != 0 {
        STAMP.store(u64::MAX, SeqCst);
        // The PR1.3 wrapper flushes the source during the default
        // start-capture handler. Do not submit our exposure before it.
        SWITCHING.store(MODE.load(SeqCst) + 2, SeqCst);
    }
}
pub extern "C" fn cancel(_: Object, _: Object) {
    VIEW_NS.store(0, SeqCst);
    for slot in &FORWARDED {
        slot.timestamp.store(u64::MAX, SeqCst);
        slot.arrival.store(0, SeqCst);
    }
    PREVIEW.store(u64::MAX, SeqCst);
    SWITCHING.store(0, SeqCst);
    REQUEST.store(1, SeqCst);
    HELD.store(0, SeqCst);
}
pub extern "C" fn ready(_: Object, _: Object) {
    let request = SWITCHING.load(SeqCst);
    if request != 0 {
        REQUEST.store(request, SeqCst);
        SWITCHING.store(0, SeqCst);
    }
}
pub fn request() -> u8 {
    let request = REQUEST.swap(1, SeqCst);
    if request > 1 {
        HELD.store(3, SeqCst);
    } else if HELD
        .try_update(SeqCst, SeqCst, |x| x.checked_sub(1))
        .is_ok()
    {
        // Reuse only the same exposure across source renegotiation.
        // No subsequent request in this transaction can fire the LEDs.
        return 9;
    }
    request as u8
}
pub fn sent(request: u8) {
    STILL.store((request != 1) as u32, SeqCst);
}
pub fn ack() -> [u8; 2] {
    (ACK.swap(0, SeqCst) as u16).to_le_bytes()
}

// Drop preview buffers racing the selector switch. Match the actual
// source timestamp against the image pad before the stock JPEG path.
pub extern "C" fn output(_: Object, buf: *mut GstBuffer, _: Object) -> i32 {
    let stamp = unsafe { (*buf).timestamp };
    if STILL.swap(0, SeqCst) != 0 {
        PREVIEW.store(u64::MAX, SeqCst);
        STAMP.store(stamp, SeqCst);
    } else {
        PREVIEW.store(stamp, SeqCst);
    }
    (SWITCHING.load(SeqCst) == 0 && REQUEST.load(SeqCst) == 1) as i32
}
// Observe only new live buffers that reached the stock wrapper's viewfinder
// pad. Neither a still nor a replay of its small buffer is a live frame.
pub extern "C" fn view(pad: Object, buf: *mut GstBuffer, _: Object) -> i32 {
    let stamp = PREVIEW.swap(u64::MAX, SeqCst);
    if stamp != u64::MAX && stamp == unsafe { (*buf).timestamp } {
        VIEW_NS.store(unsafe { gst_util_get_timestamp() }, SeqCst);
        let i = NEXT.fetch_add(1, SeqCst) as usize % FORWARDED.len();
        FORWARDED[i].timestamp.store(stamp, SeqCst);
        if !OBSERVED.swap(true, SeqCst) {
            observe_sink(pad);
        }
    }
    1
}
// The stock viewfinder has an asynchronous queue. Only acknowledge a
// sink buffer matching a fresh source timestamp, once per live frame.
extern "C" fn sink(_: Object, buf: *mut GstBuffer, _: Object) -> i32 {
    let stamp = unsafe { (*buf).timestamp };
    record(stamp, unsafe { gst_util_get_timestamp() });
    1
}
fn record(stamp: u64, at: u64) {
    if stamp == u64::MAX {
        return;
    }
    for slot in &FORWARDED {
        if slot.timestamp.load(SeqCst) == stamp
            && slot
                .timestamp
                .compare_exchange(stamp, u64::MAX, SeqCst, SeqCst)
                .is_ok()
        {
            slot.arrival.store(at, SeqCst);
            return;
        }
    }
}
// Resolve the active sink on the first live frame after NULL -> READY.
// The property notification during configuration is too early.
fn observe_sink(pad: Object) {
    unsafe {
        let wrapper = super::gst_pad_get_parent_element(pad);
        if wrapper.is_null() {
            return;
        }
        let camera = gst_object_get_parent(wrapper);
        gst_object_unref(wrapper);
        if camera.is_null() {
            return;
        }
        let mut element: Object = null_mut();
        g_object_get(
            camera,
            c"viewfinder-sink".as_ptr(),
            &mut element as *mut Object,
            null::<c_char>(),
        );
        gst_object_unref(camera);
        if !element.is_null() {
            observe(element, c"sink", sink);
            gst_object_unref(element);
        }
    }
}
// Fixed-size worker protocol: request, image acknowledgement and luma,
// previous wrapper time, sink times in ring order, and startup times.
pub fn pull(request: u8) -> [u8; 91] {
    let mut packet = [0; 91];
    packet[75..83].copy_from_slice(&LOADED.load(SeqCst).to_le_bytes());
    packet[83..].copy_from_slice(&FACTORY.load(SeqCst).to_le_bytes());
    packet[0] = request;
    packet[1..3].copy_from_slice(&ack());
    packet[3..11].copy_from_slice(&VIEW_NS.swap(0, SeqCst).to_le_bytes());
    for (dst, slot) in packet[11..75].chunks_exact_mut(8).zip(&FORWARDED) {
        dst.copy_from_slice(&slot.arrival.swap(0, SeqCst).to_le_bytes());
    }
    packet
}
pub extern "C" fn image(_: Object, buf: *mut GstBuffer, _: Object) -> i32 {
    HELD.store(0, SeqCst);
    let stamp = STAMP.swap(u64::MAX, SeqCst);
    if stamp != u64::MAX && stamp == unsafe { (*buf).timestamp } {
        super::ACCEPTED.store(stamp, SeqCst);
    } else {
        super::ACCEPTED.store(u64::MAX, SeqCst);
        ACK.store(8, SeqCst);
    }
    1
}
pub fn delivered(luma: u32) {
    ACK.store((luma << 8) | 7, SeqCst);
}
pub fn observe(element: Object, name: &core::ffi::CStr, cb: Probe) {
    if !element.is_null() {
        unsafe {
            let pad = gst_element_get_static_pad(element, name.as_ptr());
            if !pad.is_null() {
                gst_pad_add_buffer_probe(pad, cb, null_mut());
                gst_object_unref(pad);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn switch_drains_preview_and_reuses_one_exposure() {
        let mut frame = GstBuffer {
            mini_object: [0; 4],
            data: null_mut(),
            size: 0,
            timestamp: 10,
        };
        let pad = null_mut();
        SWITCHING.store(4, SeqCst);
        assert_eq!(request(), 1);
        assert_eq!(output(pad, &mut frame, pad), 0);
        ready(pad, pad);
        assert_eq!(output(pad, &mut frame, pad), 0);
        assert_eq!(request(), 4);
        // The original pipeline can flush the first queued buffer.
        sent(4);
        assert_eq!(request(), 9);
        sent(9);
        frame.timestamp = 11;
        assert_eq!(output(pad, &mut frame, pad), 1);
        assert_eq!(image(pad, &mut frame, pad), 1);
        assert_eq!(super::super::ACCEPTED.load(SeqCst), 11);
        assert_eq!(ack(), [0, 0]);
        delivered(87);
        let packet = pull(1);
        assert_eq!(packet[..3], [1, 7, 87]);
        FORWARDED[7].timestamp.store(45, SeqCst);
        FORWARDED[0].timestamp.store(46, SeqCst);
        record(u64::MAX, 1);
        record(44, 2);
        record(45, 3);
        record(45, 4);
        record(46, 5);
        let batch = pull(1);
        assert_eq!(batch.len(), 91);
        assert_eq!(&batch[11..19], &5u64.to_le_bytes());
        assert_eq!(&batch[67..75], &3u64.to_le_bytes());
        assert!(batch[19..67].iter().all(|&b| b == 0));
        assert!(pull(1)[1..].iter().all(|&b| b == 0));
        assert_eq!(request(), 1);
        assert_eq!(ack(), [0, 0]);
        SWITCHING.store(3, SeqCst);
        ready(pad, pad);
        assert_eq!(request(), 3);
        sent(3);
        output(pad, &mut frame, pad);
        frame.timestamp = 12;
        image(pad, &mut frame, pad);
        assert_eq!(ack(), [8, 0]);
        SWITCHING.store(2, SeqCst);
        ready(pad, pad);
        assert_eq!(
            [request(), request(), request(), request(), request()],
            [2, 9, 9, 9, 1]
        );
        SWITCHING.store(4, SeqCst);
        cancel(pad, pad);
        ready(pad, pad);
        assert_eq!(request(), 1);
    }
}

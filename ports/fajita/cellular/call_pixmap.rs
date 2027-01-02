// SPDX-License-Identifier: GPL-2.0-or-later
//! Local CallUi status-bar pixmap for the PR1.3 ARM32 Qt 4 raster engine.
//! The PowerVR plugin aborts when asked to lock an EGL surface on Adreno.
//! Use Qt's real QPixmap and QImage. CallUi keeps its painter and animation.
//! There is no cross-process EGL image export on this backend.
#![no_std]

use core::ffi::c_void;
type Object = *mut c_void;
unsafe extern "C" {
    #[link_name = "_Znwj"]
    fn new(size: usize) -> Object;
    #[link_name = "_ZdlPv"]
    fn delete(p: Object);
    #[link_name = "_ZN7QPixmapC1Eii"]
    fn pixmap(this: Object, width: i32, height: i32);
    #[link_name = "_ZNK7QPixmap7toImageEv"]
    fn to_image(out: Object, this: Object);
    #[link_name = "_ZNK6QImage6isNullEv"]
    fn is_null(this: Object) -> bool;
    #[link_name = "_ZN7QPixmap16convertFromImageERK6QImage6QFlagsIN2Qt19ImageConversionFlagEE"]
    fn convert(this: Object, image: Object, flags: *const u32) -> bool;
    #[link_name = "_ZN6QImageD1Ev"]
    fn destroy_image(this: Object);
}

// In the pinned ARM EABI headers both classes occupy three words.
// The virtual deleting destructor of QPixmap owns the returned pixmap.
const QT_SIZE: usize = 3 * size_of::<usize>();
#[unsafe(export_name = "_ZN16QMeeGoLivePixmap18livePixmapWithSizeEiiNS_6FormatE")]
unsafe extern "C" fn create(w: i32, h: i32, _format: i32) -> Object {
    // CallUi requests an ARGB pixmap and fills it transparently before lock.
    unsafe {
        let p = new(QT_SIZE);
        pixmap(p, w, h);
        p
    }
}
unsafe fn dispose(image: Object) {
    unsafe {
        destroy_image(image);
        delete(image);
    }
}
#[unsafe(export_name = "_ZN16QMeeGoLivePixmap4lockEP15QMeeGoFenceSync")]
unsafe extern "C" fn lock(p: Object, fence: Object) -> Object {
    if p.is_null() || !fence.is_null() {
        return core::ptr::null_mut();
    }
    // ARM C++ returns a nontrivial value through a leading result pointer.
    // QPainter detaches the shared pixels on write.
    unsafe {
        let image = new(QT_SIZE);
        to_image(image, p);
        if is_null(image) {
            dispose(image);
            return core::ptr::null_mut();
        }
        image
    }
}
#[unsafe(export_name = "_ZN16QMeeGoLivePixmap7releaseEP6QImage")]
unsafe extern "C" fn release(p: Object, image: Object) {
    if !image.is_null() {
        unsafe {
            if !p.is_null() {
                // Qt 4 QFlags has a non-trivial copy constructor. ARM EABI
                // passes the by-value ImageConversionFlags object indirectly.
                let auto_color = 0u32;
                convert(p, image, &auto_color);
            }
            dispose(image);
        }
    }
}
#[unsafe(export_name = "_ZN16QMeeGoLivePixmap6handleEv")]
unsafe extern "C" fn handle(_p: Object) -> u32 {
    // Never pass a process-local pointer or X11 resource as a PowerVR handle.
    0
}

// Unambiguous C-callable entry points for libfajita-session.so when
// applauncherd.bin has already prelinked libQtMeeGoGraphicsSystemHelper.so.4.
#[unsafe(no_mangle)]
unsafe extern "C" fn fajita_call_pixmap_create(w: i32, h: i32, format: i32) -> Object {
    unsafe { create(w, h, format) }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn fajita_call_pixmap_lock(p: Object, fence: Object) -> Object {
    unsafe { lock(p, fence) }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn fajita_call_pixmap_release(p: Object, image: Object) {
    unsafe { release(p, image) }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn fajita_call_pixmap_handle(p: Object) -> u32 {
    unsafe { handle(p) }
}

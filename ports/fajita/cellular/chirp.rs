// SPDX-License-Identifier: GPL-2.0-or-later
//! Two short, tapered test sweeps via the normal, limited speaker path.
use super::*;
#[repr(C)]
struct Format {
    kind: i32,
    rate: u32,
    channels: u8,
}
unsafe extern "C" {
    fn pa_simple_new(
        server: Str,
        name: Str,
        direction: i32,
        device: Str,
        stream: Str,
        format: *const Format,
        map: Ptr,
        attr: *const u32,
        error: *mut i32,
    ) -> Ptr;
    fn pa_simple_write(out: Ptr, buf: *const i16, bytes: usize, error: *mut i32) -> i32;
    fn pa_simple_drain(out: Ptr, error: *mut i32) -> i32;
    fn pa_simple_free(out: Ptr);
    fn alarm(s: u32) -> u32;
}
fn play() -> bool {
    let mut error = 0;
    let format = Format {
        kind: 3,
        rate: 48000,
        channels: 2,
    };
    let attr = [192000, 96000, 48000, 3840, u32::MAX];
    let out = unsafe {
        pa_simple_new(
            c"unix:/run/pulse/native".as_ptr(),
            c"Fajita".as_ptr(),
            1,
            c"fajita".as_ptr(),
            c"Speaker check".as_ptr(),
            &format,
            null_mut(),
            attr.as_ptr(),
            &mut error,
        )
    };
    if out.is_null() {
        return false;
    }
    let mut pcm = [0i16; 1920];
    let mut phase = 0i32;
    let mut ok = true;
    for block in 0..140 {
        for (i, pair) in pcm.chunks_exact_mut(2).enumerate() {
            let t = (block % 50) * 960 + i as i32;
            let mut sample = 0;
            if (50..150).contains(&block) && t < 24000 {
                // 750 to 1450 Hz, two half-second bursts with a half-second gap.
                phase = (phase + 750 + 700 * t / 24000) % 48000;
                let gain = 480.min(t).min(23999 - t);
                sample = ((12000 - (phase - 24000).abs()) * gain / 320) as i16;
            }
            pair.fill(sample);
        }
        if unsafe { pa_simple_write(out, pcm.as_ptr(), size_of_val(&pcm), &mut error) } != 0 {
            ok = false;
            break;
        }
    }
    ok &= unsafe { pa_simple_drain(out, &mut error) } == 0;
    unsafe { pa_simple_free(out) };
    ok
}
pub fn start() -> i32 {
    let id = unsafe { fork() };
    if id == 0 {
        unsafe {
            alarm(6);
            dup2(1, 0);
            _exit(i32::from(!play()))
        }
    }
    id
}

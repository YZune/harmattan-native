// SPDX-License-Identifier: GPL-2.0-or-later
//! 6T WCD934x earpiece and bottom microphone. VoiceMMode1 starts the
//! DSP session when both directions are open. No call PCM is read.
use crate::Result;
use core::{
    ffi::{CStr, c_char, c_void},
    ptr::null_mut,
};

type Ptr = *mut c_void;
type Text = &'static CStr;
#[repr(C)]
struct Config {
    channels: u32,
    rate: u32,
    period_size: u32,
    period_count: u32,
    format: u32,
    thresholds: [u32; 5],
}
unsafe extern "C" {
    fn mixer_open(card: u32) -> Ptr;
    fn mixer_close(m: Ptr);
    fn mixer_get_ctl_by_name(m: Ptr, name: *const c_char) -> Ptr;
    fn mixer_ctl_get_value(c: Ptr, id: u32) -> i32;
    fn mixer_ctl_set_value(c: Ptr, id: u32, v: i32) -> i32;
    #[cfg(daily)]
    fn mixer_ctl_get_range_max(c: Ptr) -> i32;
    fn mixer_ctl_get_num_enums(c: Ptr) -> u32;
    fn mixer_ctl_get_enum_string(c: Ptr, id: u32) -> *const c_char;
    fn pcm_open(card: u32, device: u32, flags: u32, config: *const Config) -> Ptr;
    fn pcm_is_ready(p: Ptr) -> i32;
    fn pcm_prepare(p: Ptr) -> i32;
    fn pcm_close(p: Ptr) -> i32;
    fn pcm_get_file_descriptor(p: Ptr) -> i32;
    fn ioctl(fd: i32, op: u32, ...) -> i32;
}
#[cfg(all(daily, not(test)))]
unsafe extern "C" {
    pub fn hardware_volume() -> i32;
    pub fn hardware_voice_speaker(on: i32);
    pub fn hardware_speaker_busy() -> i32;
}
#[cfg(daily)]
pub use crate::voice::audio_policy::Route;
#[derive(Clone, Copy)]
enum Setting {
    Level(i32),
    Source(Text),
}
use Setting::*;
// See sdm845-mainline UCM OnePlus/fajita VoiceCall and the board DTS.
// Keep MultiMedia3 (ordinary PR1.3 playback) on its separate QUAT port.
// WCD934x RX0 begins at -84 dB, in 1 dB steps. Use unity for the
// earpiece only. Keep the microphone and the separate speaker unchanged.
const EAR_VOLUME: Text = c"RX0 Digital Volume";
const EAR_UNITY: i32 = 84;
const TX_VOLUME: Text = c"DEC7 Volume";
const TX_LEVEL: i32 = 75;
const ROUTE: &[(Text, Setting)] = &[
    (EAR_VOLUME, Level(EAR_UNITY)),
    (c"ADC4 Volume", Level(16)),
    (TX_VOLUME, Level(TX_LEVEL)),
    (c"SLIMBUS_0_RX Audio Mixer MultiMedia1", Level(1)),
    (c"MultiMedia2 Mixer SLIMBUS_0_TX", Level(1)),
    (c"SLIMBUS_0_RX Voice Mixer VoiceMMode1", Level(1)),
    (c"VoiceMMode1 Capture Mixer SLIMBUS_0_TX", Level(1)),
    (c"SLIM RX0 MUX", Source(c"AIF1_PB")),
    (c"RX INT0 DEM MUX", Source(c"CLSH_DSM_OUT")),
    (c"AIF1_CAP Mixer SLIM TX7", Level(1)),
    (c"CDC_IF TX7 MUX", Source(c"DEC7")),
    (c"AMIC4_5 SEL", Source(c"AMIC4")),
    (c"RX INT0_1 MIX1 INP0", Source(c"RX0")),
    (c"ADC MUX7", Source(c"AMIC")),
    (c"AMIC MUX7", Source(c"ADC4")),
];
#[cfg(daily)]
const SPEAKER_ROUTE: &[(Text, Setting)] = &[
    (c"ADC4 Volume", Level(16)),
    (TX_VOLUME, Level(TX_LEVEL)),
    (c"MultiMedia2 Mixer SLIMBUS_0_TX", Level(1)),
    (c"QUAT_MI2S_RX Voice Mixer VoiceMMode1", Level(1)),
    (c"VoiceMMode1 Capture Mixer SLIMBUS_0_TX", Level(1)),
    (c"AIF1_CAP Mixer SLIM TX7", Level(1)),
    (c"CDC_IF TX7 MUX", Source(c"DEC7")),
    (c"AMIC4_5 SEL", Source(c"AMIC4")),
    (c"ADC MUX7", Source(c"AMIC")),
    (c"AMIC MUX7", Source(c"ADC4")),
];
#[cfg(daily)]
const AMP_PROFILE: Text = c"mono Profile";
#[cfg(daily)]
const AMP_VOICE_PROFILE: Text = c"VOICE_48000";
#[cfg(daily)]
const AMP_VOICE_VOLUME: Text = c"mono VOICE_48000 Playback Volume";
const MAX_SAVED: usize = 16;
// Native AArch64 sound/asound.h. VoiceMMode1 is a hostless PCM. No
// userspace audio buffer is transferred to or from this device.
const FORWARD: u32 = 0x40084149;
const START: u32 = 0x4142;
const STATUS: u32 = 0x80984120;
const DROP: u32 = 0x4143;
const RUNNING: i32 = 3;
const PERIOD: u32 = 1024;

fn start(pcm: Ptr, playback: bool) -> Result<()> {
    // q6voice starts the DSP at open. The 7.3.9 WCD934x driver only
    // enables SLIMbus in its trigger callback, after ALSA START.
    let fd = unsafe { pcm_get_file_descriptor(pcm) };
    if playback {
        // ALSA rejects START on an empty playback ring. Advance only the
        // hostless application's pointer, by one negotiated period.
        let mut frames = PERIOD as usize;
        if unsafe { ioctl(fd, FORWARD, &mut frames) } != 0 || frames != PERIOD as usize {
            return Err("forward");
        }
    }
    if unsafe { ioctl(fd, START) } != 0 {
        return Err("start");
    }
    running(pcm)
}

fn running(pcm: Ptr) -> Result<()> {
    let fd = unsafe { pcm_get_file_descriptor(pcm) };
    let mut status = [0u64; 19];
    if unsafe { ioctl(fd, STATUS, status.as_mut_ptr()) } != 0 || status[0] as i32 != RUNNING {
        return Err("state");
    }
    Ok(())
}

pub struct Handset {
    mixer: Ptr,
    pcm: [Ptr; 2],
    saved: [(Ptr, i32); MAX_SAVED],
    #[cfg(daily)]
    route: Route,
    #[cfg(daily)]
    volume: u8,
    pub step: usize,
}
impl Handset {
    pub const fn new() -> Self {
        Self {
            mixer: null_mut(),
            pcm: [null_mut(); 2],
            saved: [(null_mut(), 0); MAX_SAVED],
            #[cfg(daily)]
            route: Route::Earpiece,
            #[cfg(daily)]
            volume: 4,
            step: 0,
        }
    }
    fn enum_index(ctl: Ptr, label: Text) -> Result<i32> {
        (0..unsafe { mixer_ctl_get_num_enums(ctl) })
            .find(|&n| {
                let s = unsafe { mixer_ctl_get_enum_string(ctl, n) };
                !s.is_null() && unsafe { CStr::from_ptr(s) } == label
            })
            .ok_or("enum")
            .map(|n| n as i32)
    }
    #[cfg(inbound)]
    fn controls(&mut self, route: &[(Text, Setting)]) -> Result<()> {
        self.controls_with(route, None, false)
    }
    fn controls_with(
        &mut self,
        route: &[(Text, Setting)],
        ear_override: Option<i32>,
        amp_voice: bool,
    ) -> Result<()> {
        self.mixer = unsafe { mixer_open(0) };
        if self.mixer.is_null() {
            return Err("mixer");
        }
        let mut slot = 0usize;
        for (i, &(name, target)) in route.iter().enumerate() {
            self.step = i + 1;
            // SAFETY: the mixer owns its controls and their enum strings until close.
            let ctl = unsafe { mixer_get_ctl_by_name(self.mixer, name.as_ptr()) };
            if ctl.is_null() {
                return Err("control");
            }
            let wanted = match target {
                Level(value) => {
                    if let Some(level) = ear_override
                        && name == EAR_VOLUME
                    {
                        level
                    } else {
                        value
                    }
                }
                Source(label) => Self::enum_index(ctl, label)?,
            };
            let old = unsafe { mixer_ctl_get_value(ctl, 0) };
            if old < 0 {
                return Err("read");
            }
            let track_ear = ear_override.is_some() && name == EAR_VOLUME;
            if (old != wanted || track_ear) && slot < self.saved.len() {
                self.saved[slot] = (ctl, old);
                slot += 1;
            }
            if old != wanted && !set(ctl, wanted) {
                return Err("write");
            }
        }
        #[cfg(daily)]
        if amp_voice && slot < self.saved.len() {
            let ctl = unsafe { mixer_get_ctl_by_name(self.mixer, AMP_PROFILE.as_ptr()) };
            if !ctl.is_null()
                && let Ok(wanted) = Self::enum_index(ctl, AMP_VOICE_PROFILE)
            {
                let old = unsafe { mixer_ctl_get_value(ctl, 0) };
                if old >= 0 && old != wanted {
                    self.saved[slot] = (ctl, old);
                    slot += 1;
                    let _ = set(ctl, wanted);
                }
            }
            if slot < self.saved.len() {
                let vol_ctl = unsafe { mixer_get_ctl_by_name(self.mixer, AMP_VOICE_VOLUME.as_ptr()) };
                if !vol_ctl.is_null() {
                    let old = unsafe { mixer_ctl_get_value(vol_ctl, 0) };
                    if old >= 0 {
                        self.saved[slot] = (vol_ctl, old);
                    }
                }
            }
        }
        let _ = amp_voice;
        Ok(())
    }
    // Playback-only diagnostics must leave the voice stream as the sole
    // microphone user. Inspect existing controls and state without a read.
    #[cfg(inbound)]
    pub fn check_uplink(&self) -> Result<()> {
        if self.mixer.is_null() || self.pcm[1].is_null() {
            return Err("tx-closed");
        }
        running(self.pcm[1])?;
        let tx = unsafe { mixer_get_ctl_by_name(self.mixer, TX_VOLUME.as_ptr()) };
        if tx.is_null() || unsafe { mixer_ctl_get_value(tx, 0) } != TX_LEVEL {
            return Err("tx-level");
        }
        Ok(())
    }
    #[cfg(not(daily))]
    pub fn open(&mut self) -> Result<()> {
        self.open_pcm(ROUTE, None, false)
    }
    #[cfg(daily)]
    pub fn open_route(&mut self, route: Route, volume: u8) -> Result<()> {
        use crate::voice::audio_policy::{clamp_volume, earpiece_gain};
        let vol = clamp_volume(i32::from(volume));
        match route {
            Route::Earpiece => {
                self.open_pcm(ROUTE, Some(earpiece_gain(vol)), false)?;
            }
            Route::Speaker => {
                self.open_pcm(SPEAKER_ROUTE, None, true)?;
                let _ = self.apply_speaker_volume(vol);
            }
        }
        self.route = route;
        self.volume = vol;
        Ok(())
    }
    #[cfg(daily)]
    fn apply_speaker_volume(&self, volume: u8) -> Result<()> {
        use crate::voice::audio_policy::speaker_volume_step;
        if self.mixer.is_null() {
            return Err("mixer");
        }
        let ctl = unsafe { mixer_get_ctl_by_name(self.mixer, AMP_VOICE_VOLUME.as_ptr()) };
        if ctl.is_null() {
            return Ok(());
        }
        let max = unsafe { mixer_ctl_get_range_max(ctl) };
        if let Some(level) = speaker_volume_step(volume, max)
            && !set(ctl, level)
        {
            return Err("write");
        }
        Ok(())
    }
    #[cfg(daily)]
    pub fn set_volume(&mut self, volume: u8) -> Result<bool> {
        use crate::voice::audio_policy::{clamp_volume, earpiece_gain};
        let vol = clamp_volume(i32::from(volume));
        if self.mixer.is_null() || vol == self.volume {
            return Ok(false);
        }
        match self.route {
            Route::Earpiece => {
                let ctl = unsafe { mixer_get_ctl_by_name(self.mixer, EAR_VOLUME.as_ptr()) };
                if ctl.is_null() {
                    return Err("control");
                }
                if !set(ctl, earpiece_gain(vol)) {
                    return Err("write");
                }
            }
            Route::Speaker => {
                self.apply_speaker_volume(vol)?;
            }
        }
        self.volume = vol;
        Ok(true)
    }
    fn open_pcm(
        &mut self,
        route: &[(Text, Setting)],
        ear_override: Option<i32>,
        amp_voice: bool,
    ) -> Result<()> {
        self.controls_with(route, ear_override, amp_voice)?;
        let cfg = Config {
            channels: 1,
            rate: 8000,
            period_size: PERIOD,
            period_count: 4,
            format: 0,
            thresholds: [0; 5],
        };
        for (i, flags) in [0, 0x10000000].into_iter().enumerate() {
            self.step = route.len() + i + 1;
            // SAFETY: tinyalsa copies pcm_config. Keep ownership on all error paths.
            let pcm = unsafe { pcm_open(0, 6, flags, &cfg) };
            self.pcm[i] = pcm;
            if pcm.is_null() || unsafe { pcm_is_ready(pcm) } == 0 {
                return Err("open");
            }
            if unsafe { pcm_prepare(pcm) } != 0 {
                return Err("prepare");
            }
        }
        for (i, &pcm) in self.pcm.iter().enumerate() {
            self.step = route.len() + 3 + i;
            start(pcm, i == 0)?;
        }
        Ok(())
    }
    pub fn close(&mut self) -> Result<()> {
        let mut clean = true;
        for p in self.pcm.iter_mut().rev() {
            if !p.is_null() {
                // Stop the BE trigger before the DSP shuts down on close.
                // A failed open may have no file descriptor to drop.
                if unsafe { pcm_is_ready(*p) } != 0 {
                    unsafe {
                        ioctl(pcm_get_file_descriptor(*p), DROP);
                    }
                }
                clean &= unsafe { pcm_close(*p) } == 0;
                *p = null_mut();
            }
        }
        if !self.mixer.is_null() {
            for (control, level) in self.saved.iter_mut().rev() {
                if !control.is_null() {
                    clean &= set(*control, *level);
                    *control = null_mut();
                }
            }
            unsafe { mixer_close(self.mixer) };
            self.mixer = null_mut();
        }
        #[cfg(daily)]
        {
            self.route = Route::Earpiece;
        }
        if clean {
            Ok(())
        } else {
            Err("handset-restore")
        }
    }
}
fn set(control: Ptr, level: i32) -> bool {
    unsafe {
        mixer_ctl_set_value(control, 0, level) == 0 && mixer_ctl_get_value(control, 0) == level
    }
}

#[cfg(inbound)]
pub mod acoustic {
    use super::*;
    use crate::Io;
    // Existing top mic path from acoustic.h, distinct from VoiceMMode1.
    const TOP: &[(Text, Setting)] = &[
        (c"ADC3 Volume", Level(16)),
        (c"DEC6 Volume", Level(75)),
        (c"MultiMedia4 Mixer SLIMBUS_1_TX", Level(1)),
        (c"AIF2_CAP Mixer SLIM TX6", Level(1)),
        (c"CDC_IF TX6 MUX", Source(c"DEC6")),
        (c"ADC MUX6", Source(c"AMIC")),
        (c"AMIC MUX6", Source(c"ADC3")),
    ];
    #[repr(C)]
    struct Transfer {
        result: isize,
        buf: *mut i16,
        frames: usize,
    }
    unsafe extern "C" {
        fn fork() -> i32;
        fn alarm(seconds: u32) -> u32;
        fn waitpid(pid: i32, status: *mut i32, opts: i32) -> i32;
        fn kill(pid: i32, sig: i32) -> i32;
        fn _exit(status: i32) -> !;
    }
    // No audio file or IPC stream. Return only detection flags.
    fn compare(repeat: Option<&Handset>) -> i32 {
        use crate::voice::measurement::*;
        let cfg = Config {
            channels: 2,
            rate: RATE as u32,
            period_size: FRAMES as u32,
            period_count: 4,
            format: 0,
            thresholds: [0; 5],
        };
        let pcm = unsafe { pcm_open(0, 3, 0x10000000 | 0x4, &cfg) };
        if pcm.is_null() || unsafe { pcm_is_ready(pcm) } == 0 {
            return 4;
        }
        if unsafe { pcm_prepare(pcm) } != 0 {
            return 5;
        }
        let fd = unsafe { pcm_get_file_descriptor(pcm) };
        let mut samples = [0i16; FRAMES * 2];
        let mut sums = [0u64; 6];
        let mut counts = [0u64; 6];
        let blocks = if repeat.is_some() { EXTENDED } else { BLOCKS };
        for block in 0..blocks {
            if let Some(call) = repeat
                && (block == 11 * RATE / FRAMES || block == 21 * RATE / FRAMES)
            {
                if running(call.pcm[0]).is_err() {
                    return 16;
                }
                if running(call.pcm[1]).is_err() {
                    return 17;
                }
                let rx = unsafe { mixer_get_ctl_by_name(call.mixer, EAR_VOLUME.as_ptr()) };
                if rx.is_null() || unsafe { mixer_ctl_get_value(rx, 0) } != EAR_UNITY {
                    return 18;
                }
            }
            let mut transfer = Transfer {
                result: 0,
                buf: samples.as_mut_ptr(),
                frames: FRAMES,
            };
            // SNDRV_PCM_IOCTL_READI_FRAMES, Linux AArch64.
            let ok = unsafe { ioctl(fd, 0x80184151u32, &mut transfer) } == 0
                && transfer.result == FRAMES as isize;
            if ok && let Some(i) = extended_slot(block) {
                sums[i] += samples
                    .iter()
                    .map(|&s| u64::from(s.unsigned_abs()))
                    .sum::<u64>();
                counts[i] += samples.len() as u64;
            }
            for s in &mut samples {
                unsafe {
                    core::ptr::write_volatile(s, 0);
                }
            }
            if !ok {
                return 6;
            }
        }
        unsafe {
            pcm_close(pcm);
        }
        if repeat.is_some() {
            repeated(sums, counts)
        } else {
            result(
                [sums[0], sums[1], sums[2], sums[3]],
                [counts[0], counts[1], counts[2], counts[3]],
            )
        }
    }

    pub struct Meter {
        route: Handset,
        child: i32,
    }
    impl Meter {
        pub const fn new() -> Self {
            Self {
                route: Handset::new(),
                child: -1,
            }
        }
        pub fn start(&mut self, io: &mut impl Io, repeat: Option<&Handset>) -> Result<()> {
            if self.route.controls(TOP).is_ok() {
                self.child = unsafe { fork() };
                if self.child == 0 {
                    unsafe {
                        alarm(if repeat.is_some() { 29 } else { 22 });
                        _exit(compare(repeat))
                    }
                }
                if self.child > 0 {
                    return if repeat.is_some() {
                        io.report(format_args!("PHONE meter=repeat\n"))
                    } else {
                        io.report(format_args!("PHONE meter=started\n"))
                    };
                }
            }
            self.route.close()?;
            io.report(format_args!("PHONE meter=unavailable\n"))
        }
        pub fn poll(&mut self, io: &mut impl Io) -> Result<()> {
            if self.child > 0 {
                let mut status = 0;
                if unsafe { waitpid(self.child, &mut status, 1) } == self.child {
                    self.child = -1;
                    self.route.close()?;
                    use crate::voice::measurement::REPEAT_FLAG;
                    let bits = status >> 8;
                    if status & 127 == 0 && (REPEAT_FLAG..2 * REPEAT_FLAG).contains(&bits) {
                        return io.report(format_args!(
                            "PHONE repeat=done early={} speech={} late={}\n",
                            bits & 1,
                            bits >> 1 & 1,
                            bits >> 2 & 1
                        ));
                    }
                    let result = if status & 127 != 0 {
                        "timeout"
                    } else {
                        match status >> 8 {
                            0 => "quiet",
                            1 => "cue",
                            2 => "speech",
                            3 => "both",
                            4 => "open",
                            5 => "prepare",
                            6 => "read",
                            7 => "silent",
                            16 => "playback",
                            17 => "capture",
                            18 => "volume",
                            _ => "unknown",
                        }
                    };
                    io.report(format_args!("PHONE meter={result}\n"))?;
                }
            }
            Ok(())
        }
        pub fn close(&mut self) -> Result<()> {
            if self.child > 0 {
                let mut status = 0;
                unsafe {
                    kill(self.child, 9);
                    waitpid(self.child, &mut status, 0);
                }
                self.child = -1;
            }
            self.route.close()
        }
    }
}

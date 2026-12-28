// SPDX-License-Identifier: GPL-2.0-only
//! CPU-rendered KMS scanout on the internal DSI connector.
//! No fbcon, GPU or mode cycling. The caller supplies the verified pixels.
use std::ffi::{c_int, c_void};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read};
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::ptr;
use std::thread::sleep;
use std::time::{Duration, Instant};

const WIDTH: u32 = 1264;
const HEIGHT: u32 = 2780;
const CLOCK: u32 = 1318 * 5692 * 60 / 1000;
const H: [u16; 5] = [1264, 1290, 1292, 1318, 0];
const V: [u16; 5] = [2780, 5648, 5650, 5692, 0];
const XRGB8888: u32 = u32::from_le_bytes(*b"XR24");
#[cfg(any(not(xorg), test))]
const BARS: [u32; 4] = [0x00dc_0000, 0x0000_dc00, 0x0000_00dc, 0x00dc_dcdc];
// SMMU driver, MDSS group and the display driver's paging-domain attachment.
const ATTACHED: u64 = 1 << 43;
const ARMED: u64 = 1 << 45;
const FAULT: u64 = 1 << 47;
const PAGING: u64 = ATTACHED | (1 << 9) | 1;
const HOLD: Duration = Duration::from_secs(55);

// ARM64 Linux include/uapi/drm/drm_mode.h. All pointers are u64, including
// pointers to arrays of u32 IDs. No data from the host enters these calls.
#[repr(C)]
#[derive(Default)]
struct Resources {
    fbs: u64,
    crtcs: u64,
    connectors: u64,
    encoders: u64,
    nfb: u32,
    ncrtc: u32,
    nconn: u32,
    nenc: u32,
    limits: [u32; 4],
}

#[repr(C)]
#[derive(Default, Clone, Copy)]
struct Mode {
    clock: u32,
    h: [u16; 5],
    v: [u16; 5],
    refresh: u32,
    flags: u32,
    kind: u32,
    name: [u8; 32],
}

impl Mode {
    fn matches(&self) -> bool {
        self.h == H && self.v == V && self.clock == CLOCK && self.refresh == 60 && self.flags == 0
    }
}

#[repr(C)]
#[derive(Default)]
struct Connector {
    encoders: u64,
    modes: u64,
    properties: u64,
    values: u64,
    nmode: u32,
    nprop: u32,
    nenc: u32,
    encoder: u32,
    id: u32,
    kind: u32,
    index: u32,
    connected: u32,
    geometry: [u32; 4],
}
impl Connector {
    fn internal(&self) -> bool {
        self.id != 0 && self.kind == 16 && self.connected == 1 && self.nmode == 1 && self.nenc == 1
    }
}

#[repr(C)]
#[derive(Default)]
struct Encoder {
    id: u32,
    kind: u32,
    crtc: u32,
    possible: u32,
    clones: u32,
}

#[repr(C)]
#[derive(Default)]
struct Crtc {
    connectors: u64,
    count: u32,
    id: u32,
    fb: u32,
    x: u32,
    y: u32,
    gamma: u32,
    valid: u32,
    mode: Mode,
}

#[repr(C)]
#[derive(Default)]
struct Dumb {
    height: u32,
    width: u32,
    bpp: u32,
    flags: u32,
    handle: u32,
    pitch: u32,
    size: u64,
}

impl Dumb {
    fn layout(&self) -> Option<(usize, usize)> {
        let size = usize::try_from(self.size).ok()?;
        let pitch = self.pitch as usize;
        (self.width == WIDTH
            && self.height == HEIGHT
            && self.bpp == 32
            && self.handle != 0
            && (4 * WIDTH as usize..=8192).contains(&pitch)
            && pitch.is_multiple_of(4)
            && size.is_multiple_of(4096)
            && (pitch * HEIGHT as usize..=24 * 1024 * 1024).contains(&size))
        .then_some((pitch / 4, size))
    }
}

#[repr(C)]
#[derive(Default)]
struct Mapping {
    handle: u32,
    pad: u32,
    offset: u64,
}

#[repr(C)]
#[derive(Default)]
struct Fb {
    id: u32,
    width: u32,
    height: u32,
    format: u32,
    flags: u32,
    handles: [u32; 4],
    pitches: [u32; 4],
    offsets: [u32; 4],
    modifiers: [u64; 4],
}

unsafe extern "C" {
    fn ioctl(fd: c_int, request: c_int, ...) -> c_int;
    fn mmap(
        addr: *mut c_void,
        len: usize,
        prot: c_int,
        flags: c_int,
        fd: c_int,
        offset: i64,
    ) -> *mut c_void;
    fn munmap(addr: *mut c_void, len: usize) -> c_int;
}

const fn request<T>(number: u8) -> c_int {
    (0xc000_6400u32 | (size_of::<T>() as u32) << 16 | number as u32) as c_int
}

type Failure = (u8, i32);
fn errno() -> i32 {
    io::Error::last_os_error()
        .raw_os_error()
        .filter(|e| (1..=4095).contains(e))
        .unwrap_or(4095)
}

// Each call below pairs one local repr(C) value with its Linux _IOWR number.
// Resources and Connector always point to live arrays of the stated capacity.
fn call<T>(card: &File, step: u8, number: u8, data: &mut T) -> Result<(), Failure> {
    if unsafe { ioctl(card.as_raw_fd(), request::<T>(number), data as *mut T) } == 0 {
        Ok(())
    } else {
        Err((step, errno()))
    }
}

#[cfg(any(not(xorg), test))]
pub fn paint(pixels: &mut [u32], stride: usize) {
    // Black border and gutters make edge clipping and channel order visible.
    // Avoid touching scanline padding or extra mapped pages.
    const EDGE: usize = 72;
    const GAP: usize = 16;
    const BAR: usize = (WIDTH as usize - 2 * EDGE - 3 * GAP) / 4;
    for (y, row) in pixels
        .chunks_exact_mut(stride)
        .take(HEIGHT as usize)
        .enumerate()
    {
        let line = &mut row[..WIDTH as usize];
        line.fill(0);
        if (420..HEIGHT as usize - 420).contains(&y) {
            for (i, &color) in BARS.iter().enumerate() {
                let start = EDGE + i * (BAR + GAP);
                line[start..start + BAR].fill(color);
            }
        }
    }
}

fn draw(card: &File, dumb: &Dumb, paint: impl FnOnce(&mut [u32], usize)) -> Result<(), Failure> {
    mapping(card, dumb, 3, |p, size, stride| {
        // Only the newly allocated or inactive page is writable.
        paint(
            unsafe { std::slice::from_raw_parts_mut(p, size / 4) },
            stride,
        );
    })
}

fn mapping<T>(
    card: &File,
    dumb: &Dumb,
    protection: i32,
    op: impl FnOnce(*mut u32, usize, usize) -> T,
) -> Result<T, Failure> {
    let (stride, size) = dumb.layout().ok_or((5, 1005))?;
    let mut map = Mapping {
        handle: dumb.handle,
        ..Default::default()
    };
    call(card, 6, 0xb3, &mut map)?;
    let offset = i64::try_from(map.offset).map_err(|_| (6, 1006))?;
    if offset % 4096 != 0 {
        return Err((6, 1006));
    }
    // Map only the validated object for the duration of this operation.
    let p = unsafe {
        mmap(
            ptr::null_mut(),
            size,
            protection,
            1,
            card.as_raw_fd(),
            offset,
        )
    };
    if p.addr() == usize::MAX {
        return Err((6, errno()));
    }
    if p.is_null() {
        unsafe {
            munmap(p, size);
        }
        return Err((6, 1006));
    }
    let result = op(p.cast::<u32>(), size, stride);
    if unsafe { munmap(p, size) } != 0 {
        return Err((6, errno()));
    }
    Ok(result)
}

fn open_card() -> Result<File, Failure> {
    let start = Instant::now();
    loop {
        match OpenOptions::new()
            .read(true)
            .write(true)
            .open("/dev/dri/card0")
        {
            Ok(card) => return Ok(card),
            Err(e)
                if e.kind() == io::ErrorKind::NotFound
                    && start.elapsed() < Duration::from_secs(8) =>
            {
                sleep(Duration::from_millis(100))
            }
            Err(e) => return Err((1, e.raw_os_error().unwrap_or(4095))),
        }
    }
}

fn route(card: &File) -> Result<(u32, u32, u32, Mode), Failure> {
    let mut crtcs = [0u32; 8];
    let mut id = 0u32;
    let mut res = Resources {
        crtcs: crtcs.as_mut_ptr() as u64,
        ncrtc: crtcs.len() as u32,
        connectors: (&raw mut id) as u64,
        nconn: 1,
        ..Default::default()
    };
    call(card, 2, 0xa0, &mut res)?;
    if res.nconn != 1 || id == 0 || res.ncrtc == 0 || res.ncrtc as usize > crtcs.len() {
        return Err((2, 1002));
    }
    // A zero mode count asks the DRM master to probe first. Only supply
    // space for one mode and one encoder after confirming both counts.
    let mut first = Connector {
        id,
        ..Default::default()
    };
    call(card, 3, 0xa7, &mut first)?;
    if !first.internal() {
        return Err((3, 1003));
    }
    let mut mode = Mode::default();
    let mut encoder = 0u32;
    let mut conn = Connector {
        id,
        modes: (&raw mut mode) as u64,
        nmode: 1,
        encoders: (&raw mut encoder) as u64,
        nenc: 1,
        ..Default::default()
    };
    call(card, 3, 0xa7, &mut conn)?;
    if !conn.internal() || conn.id != id || !mode.matches() || mode.kind & 8 == 0 || encoder == 0 {
        return Err((3, 1013));
    }
    let mut enc = Encoder {
        id: encoder,
        ..Default::default()
    };
    call(card, 4, 0xa6, &mut enc)?;
    let (pipe, &crtc) = crtcs[..res.ncrtc as usize]
        .iter()
        .enumerate()
        .find(|(i, c)| enc.possible & (1 << i) != 0 && **c != 0)
        .ok_or((4, 1004))?;
    let mut state = Crtc {
        id: crtc,
        ..Default::default()
    };
    call(card, 4, 0xa1, &mut state)?;
    if state.valid != 0 || state.fb != 0 {
        return Err((4, 1014));
    }
    Ok((id, crtc, pipe as u32, mode))
}

#[cfg(live)]
#[path = "flip.rs"]
pub mod flip;

pub struct Scanout {
    #[cfg(live)]
    front: (Dumb, u32),
    #[cfg(live)]
    back: Option<(Dumb, u32)>,
    #[cfg(live)]
    pub clock: flip::Clock,
    #[cfg(live)]
    pipe: u32,
    card: File,
    crtc: u32,
    since: Instant,
}

impl Scanout {
    pub fn expired(&self) -> bool {
        self.since.elapsed() >= HOLD
    }

    fn page(card: &File, paint: impl FnOnce(&mut [u32], usize)) -> Result<(Dumb, u32), Failure> {
        let mut buffer = Dumb {
            width: WIDTH,
            height: HEIGHT,
            bpp: 32,
            ..Default::default()
        };
        call(card, 5, 0xb2, &mut buffer)?;
        draw(card, &buffer, paint)?;
        let mut fb = Fb {
            width: WIDTH,
            height: HEIGHT,
            format: XRGB8888,
            handles: [buffer.handle, 0, 0, 0],
            pitches: [buffer.pitch, 0, 0, 0],
            ..Default::default()
        };
        call(card, 7, 0xb8, &mut fb)?;
        if fb.id == 0 {
            return Err((7, 1007));
        }
        Ok((buffer, fb.id))
    }

    fn active(&self, fb: u32) -> Result<(), Failure> {
        let mut current = Crtc {
            id: self.crtc,
            ..Default::default()
        };
        call(&self.card, 9, 0xa1, &mut current)?;
        if current.valid != 1
            || current.fb != fb
            || current.id != self.crtc
            || current.x != 0
            || current.y != 0
            || !current.mode.matches()
        {
            return Err((9, 1009));
        }
        Ok(())
    }

    fn show(paint: impl FnOnce(&mut [u32], usize)) -> Result<Self, Failure> {
        prepare_display()?;
        let card = open_card()?;
        let (flags, detail) = diagnostics();
        // No display traffic if the SMMU faulted, the device lacks a
        // group or the kernel log could not be checked before modesetting.
        if !can_modeset(flags, detail) {
            return Err((1, 1001));
        }
        let (connector, crtc, pipe, mode) = route(&card)?;
        let (buffer, fb) = Self::page(&card, paint)?;
        #[cfg(not(live))]
        let _ = (buffer, pipe);
        let mut setting = Crtc {
            connectors: (&raw const connector) as u64,
            count: 1,
            id: crtc,
            fb,
            valid: 1,
            mode,
            ..Default::default()
        };
        call(&card, 8, 0xa2, &mut setting)?;
        let owner = Self {
            card,
            crtc,
            since: Instant::now(),
            #[cfg(live)]
            pipe,
            #[cfg(live)]
            front: (buffer, fb),
            #[cfg(live)]
            back: None,
            #[cfg(live)]
            clock: flip::Clock::default(),
        };
        sleep(Duration::from_millis(500));
        owner.active(fb)?;
        Ok(owner)
    }
}

impl Drop for Scanout {
    fn drop(&mut self) {
        // Disable before close. The last DRM fd owns the fb and GEM handle.
        let mut stop = Crtc {
            id: self.crtc,
            ..Default::default()
        };
        let _ = call(&self.card, 8, 0xa2, &mut stop);
    }
}

// Count only known classes of messages. Never export kernel text, paths,
// addresses, boot arguments or panel IDs over the diagnostic gadget.
fn classify(line: &str) -> u16 {
    if line.contains("AA551 timing sequence selected for 60 Hz") {
        return 0x80;
    }
    if line.contains("AA551 timing sequence selected for") {
        return 0x100;
    }
    let Some((level, body)) = line.split_once(';') else {
        return 0;
    };
    let Some(priority) = level.split(',').next().and_then(|s| s.parse::<u8>().ok()) else {
        return 0;
    };
    if priority & 7 > 3 {
        return 0;
    }
    let text = body.to_ascii_lowercase();
    let mut flags = 0;
    for (bit, words) in [
        (0x200, &["aa551", "ae94000.dsi.0"][..]),
        (0x400, &["dsi", "ae95000"][..]),
        (0x800, &["dpu", "mdss", "display-controller"][..]),
        (0x1000, &["smmu", "iommu"][..]),
        (0x2000, &["dispcc", "disp_cc", "af00000"][..]),
        (0x4000, &["[drm", "msm_drm"][..]),
    ] {
        if words.iter().any(|s| text.contains(s)) {
            flags |= bit;
        }
    }
    if flags != 0 && (text.contains("timeout") || text.contains("timed out")) {
        flags |= 0x8000;
    }
    flags
}

// Preserve the 16 provider flags and existing paging, reset and fault bits.
fn providers() -> u64 {
    use std::path::Path;
    let base = Path::new("/sys/bus/platform/devices");
    let mdss = base.join("ae00000.display-subsystem");
    let mut bits = 0u64;
    for (i, name) in [
        "15000000.iommu",
        "1f40000.hwlock",
        "1780000.interconnect",
        "1600000.interconnect",
        "24100000.interconnect",
        "interconnect-1",
        "81d00000.smem",
        "qcom-socinfo",
    ]
    .iter()
    .enumerate()
    {
        if fs::read_link(base.join(name).join("driver")).is_ok() {
            bits |= 1 << i;
        }
    }
    for (i, path) in [
        mdss.clone(),
        mdss.join("iommu_group"),
        mdss.join("of_node"),
        base.join("a600000.usb/iommu_group"),
        base.join("../drivers/msm-mdss"),
        base.join("../drivers/qcom-smem"),
        base.join("ae01000.display-controller"),
        base.join("ae94000.dsi"),
    ]
    .iter()
    .enumerate()
    {
        if path.exists() {
            bits |= 1 << (i + 8);
        }
    }
    bits
}

fn events(line: &str) -> u64 {
    // Only kernel-generated markers on the first line count. Keep device
    // metadata, addresses and log text off the serial link.
    let body = line.lines().next().unwrap_or_default();
    if body.ends_with("AA551 paging attached") {
        ATTACHED
    } else if body.ends_with("AA551 bootloader armed") {
        ARMED
    } else if body
        .to_ascii_lowercase()
        .contains("unhandled context fault")
    {
        FAULT
    } else {
        0
    }
}

fn diagnostics() -> (u16, u64) {
    let mut detail = providers();
    let mut flags = 0;
    for (index, name) in [
        "af00000.clock-controller",
        "ae00000.display-subsystem",
        "ae01000.display-controller",
        "ae94000.dsi",
        "ae95000.phy",
    ]
    .iter()
    .enumerate()
    {
        if fs::read_link(format!("/sys/bus/platform/devices/{name}/driver")).is_ok() {
            flags |= 1 << index;
        }
    }
    if fs::read_to_string("/sys/class/backlight/ae94000.dsi.0/brightness")
        .is_ok_and(|s| s.trim() == "640")
    {
        flags |= 0x20;
    }
    if let Ok(mut log) = OpenOptions::new()
        .read(true)
        .custom_flags(0x800)
        .open("/dev/kmsg")
    {
        let mut row = [0u8; 8192];
        for _ in 0..4096 {
            match log.read(&mut row) {
                Ok(0) => break,
                Ok(n) => {
                    let line = String::from_utf8_lossy(&row[..n]);
                    flags |= classify(&line);
                    detail |= events(&line);
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    flags |= 0x40;
                    break;
                }
                Err(_) => break,
            }
        }
    }
    (flags, detail)
}

fn may_probe(flags: u16, detail: u64, fastboot: bool) -> bool {
    // DISPCC is bound and the log was drained. All 14 prerequisites
    // must be present, with neither child already populated.
    flags == 0x41
        && detail & 0xffff == 0x3fff
        && detail & (FAULT | ATTACHED) == 0
        && (!fastboot || detail & ARMED != 0)
}

fn prepare_display() -> Result<(), Failure> {
    let (flags, detail) = diagnostics();
    if !may_probe(flags, detail, cfg!(return_fastboot)) {
        return Err((1, 1008));
    }
    // One synchronous request from PID 1. The child drivers can finish
    // asynchronously, so open_card() separately bounds the discovery wait.
    fs::write(
        "/sys/bus/platform/drivers_probe",
        b"ae00000.display-subsystem",
    )
    .map_err(|e| (1, e.raw_os_error().unwrap_or(4095)))
}

fn can_modeset(flags: u16, detail: u64) -> bool {
    // Require all five driver bindings, the backlight request and the
    // complete log. The panel sequence marker comes only after modesetting.
    flags == 0x7f && detail & (PAGING | FAULT) == PAGING
}

pub struct Report {
    step: u8,
    error: i32,
    flags: u16,
    detail: u64,
}
impl Report {
    pub fn ok(&self) -> bool {
        self.step == 10
            && self.error == 0
            && self.flags == 0xff
            && self.detail & (PAGING | FAULT) == PAGING
    }

    pub fn summary(&self) -> String {
        format!(
            " D{} E{} K{:04x} B{:016x}",
            self.step, self.error, self.flags, self.detail
        )
    }
}

pub fn start(
    ready: bool,
    connected: bool,
    paint: impl FnOnce(&mut [u32], usize),
) -> (Report, Option<Scanout>) {
    if !ready {
        return (
            Report {
                step: 0,
                error: 1000,
                flags: 0,
                detail: 0,
            },
            None,
        );
    }
    let result = if connected {
        Scanout::show(paint)
    } else {
        Err((1, 1009))
    };
    let (flags, detail) = diagnostics();
    match result {
        Ok(frame) => {
            let report = Report {
                step: 10,
                error: 0,
                flags,
                detail,
            };
            // On any reported display error, turn it off immediately.
            let frame = report.ok().then_some(frame);
            (report, frame)
        }
        Err((step, error)) => (
            Report {
                step,
                error,
                flags,
                detail,
            },
            None,
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn linux_arm64_abi() {
        assert_eq!(request::<Resources>(0xa0) as u32, 0xc04064a0);
        assert_eq!(request::<Crtc>(0xa2) as u32, 0xc06864a2);
        assert_eq!(request::<Connector>(0xa7) as u32, 0xc05064a7);
        assert_eq!(request::<Encoder>(0xa6) as u32, 0xc01464a6);
        assert_eq!(request::<Dumb>(0xb2) as u32, 0xc02064b2);
        assert_eq!(request::<Mapping>(0xb3) as u32, 0xc01064b3);
        assert_eq!(request::<Fb>(0xb8) as u32, 0xc06864b8);
        assert_eq!(std::mem::offset_of!(Crtc, mode), 36);
        assert_eq!(std::mem::offset_of!(Fb, modifiers), 72);
        assert_eq!(std::mem::offset_of!(Connector, connected), 60);
        assert_eq!(XRGB8888, 0x34325258);
    }

    #[test]
    fn only_one_internal_60hz_mode() {
        let mut conn = Connector {
            id: 1,
            kind: 16,
            connected: 1,
            nmode: 1,
            nenc: 1,
            ..Default::default()
        };
        assert!(conn.internal());
        conn.kind = 10;
        assert!(!conn.internal());
        conn.kind = 16;
        conn.nmode = 2;
        assert!(!conn.internal());
        let mode = Mode {
            h: H,
            v: V,
            clock: CLOCK,
            refresh: 60,
            kind: 72,
            ..Default::default()
        };
        assert!(mode.matches());
        for other in [
            Mode {
                clock: CLOCK + 1,
                ..mode
            },
            Mode {
                refresh: 120,
                ..mode
            },
            Mode {
                v: [2780, 2802, 2804, 2846, 0],
                ..mode
            },
            Mode { flags: 1, ..mode },
        ] {
            assert!(!other.matches());
        }
    }

    #[test]
    fn drawing_preserves_padding_and_outside_rows() {
        let stride = 1280;
        let mut buf = Dumb {
            width: WIDTH,
            height: HEIGHT,
            bpp: 32,
            handle: 1,
            pitch: stride * 4,
            size: (stride as u64 * 4 * HEIGHT as u64).next_multiple_of(4096),
            flags: 0,
        };
        let (stride, len) = buf.layout().unwrap();
        let mut pixels = vec![u32::MAX; len / 4 + stride];
        paint(&mut pixels, stride);
        for (y, line) in pixels.chunks_exact(stride).enumerate() {
            assert!(line[1264..].iter().all(|&v| v == u32::MAX));
            if y >= 2780 {
                assert!(line.iter().all(|&v| v == u32::MAX));
            } else if !(420..2360).contains(&y) {
                assert!(line[..1264].iter().all(|&v| v == 0));
            } else {
                assert_eq!(
                    [line[0], line[348], line[632], line[916], line[1263]],
                    [0; 5]
                );
                assert_eq!([line[180], line[480], line[780], line[1080]], BARS);
            }
        }
        buf.size -= 4096;
        assert!(buf.layout().is_none());
        buf.size += 4096;
        for pitch in [0, 5055, 5057, 8196, u32::MAX] {
            buf.pitch = pitch;
            assert!(buf.layout().is_none());
        }
    }

    #[test]
    fn only_probe_an_idle_display_after_all_dependencies() {
        let ready = 0x3fff | ARMED;
        assert!(may_probe(0x41, ready, true));
        assert!(may_probe(0x41, ready & !ARMED, false));
        for flags in [0, 1, 0x43, 0x1041, 0x841] {
            assert!(!may_probe(flags, ready, true));
        }
        for bit in (0..16).chain([43, 45, 47]) {
            assert!(!may_probe(0x41, ready ^ (1 << bit), true));
        }
        let (report, frame) = start(true, false, paint);
        assert!(!report.ok() && frame.is_none());
        assert_eq!((report.step, report.error), (1, 1009));
    }

    #[test]
    fn modeset_requires_bindings_and_fault_free_paging() {
        assert!(can_modeset(0x7f, PAGING));
        for bit in 0..16 {
            assert!(!can_modeset(0x7f ^ (1 << bit), PAGING));
        }
        for bit in [0, 9, 43, 47] {
            assert!(!can_modeset(0x7f, PAGING ^ (1 << bit)));
        }
    }

    #[test]
    fn readiness_and_errors_remain_distinct() {
        assert_eq!(
            events("6,7,1,-;pmic: AA551 bootloader armed\n SUBSYSTEM=platform\n"),
            ARMED
        );
        assert_eq!(events("3,7,1,-;Unhandled context fault"), FAULT);
        assert_eq!(events("3,7,1,-;FSR = 0, SID=0x1c02"), 0);
        assert_eq!(events("6,7,1,-;something\n AA551 paging attached"), 0);
        assert_eq!(events("3,7,1,-;irrelevant"), 0);
        assert_eq!(events("6,7,1,-;AA551 paging attached"), 1 << 43);
        assert!(
            !Report {
                step: 10,
                error: 0,
                flags: 0xff,
                detail: 0x201
            }
            .ok()
        );
        assert!(
            !Report {
                step: 10,
                error: 0,
                flags: 0xff,
                detail: 1
            }
            .ok()
        );
    }

    #[test]
    fn failure_and_missing_evidence_are_not_success() {
        let (skip, owner) = start(false, false, paint);
        assert!(owner.as_ref().is_none_or(Scanout::expired) && owner.is_none());
        assert!(!skip.ok());
        assert_eq!(skip.summary(), " D0 E1000 K0000 B0000000000000000");
        assert_eq!(
            classify("6,1,2,-;AA551 timing sequence selected for 60 Hz"),
            0x80
        );
        assert_eq!(
            classify("6,1,2,-;AA551 timing sequence selected for 90 Hz"),
            0x100
        );
        assert_eq!(classify("3,9,10,-;aa551 ae94000.dsi.0: timeout"), 0x8600);
        assert_eq!(classify("6,9,10,-;dpu default"), 0);
        assert_eq!(classify("3,9,10,-;irrelevant"), 0);
        let pass = Report {
            step: 10,
            error: 0,
            flags: 0xff,
            detail: PAGING,
        };
        assert!(pass.ok());
        assert_eq!(pass.summary(), " D10 E0 K00ff B0000080000000201");
        for flags in [0, 0x7f, 0xfe, 0xdf, 0xbf, 0x1ff, 0x80ff, 0x4ff] {
            assert!(!Report { flags, ..pass }.ok());
        }
    }
}

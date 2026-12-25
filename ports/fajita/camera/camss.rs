// SPDX-License-Identifier: GPL-2.0-only
//! Linux 7.3.9 arm64 media controller and V4L2 multi-planar capture ABI.
//! Only the rear IMX519, CSIPHY0, CSID0 and VFE0 RDI0 are linked.
use crate::pixels::Mode;
use std::ffi::c_void;
use std::fs::{self, File};
use std::io::{self, Result};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::ptr::null_mut;

unsafe extern "C" {
    fn ioctl(fd: i32, request: i32, ...) -> i32;
    fn mmap(addr: *mut c_void, len: usize, prot: i32, flags: i32, fd: i32, offset: i64) -> *mut u8;
    fn munmap(addr: *mut u8, len: usize) -> i32;
    fn poll(fds: *mut PollFd, count: usize, timeout: i32) -> i32;
}

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

const MPLANE: u32 = 9;
const MMAP: u32 = 1;
const VBLANK: u32 = 0x9e0901;
const EXPOSURE: u32 = 0x980911;
const GAIN: u32 = 0x9e0903;

fn check(valid: bool, error: &'static str) -> Result<()> {
    if valid {
        Ok(())
    } else {
        Err(io::Error::other(error))
    }
}

// AArch64 ioctl encodes the exact argument size in the request. Keep the
// buffers eight-byte aligned even for the packed substructures.
#[repr(C, align(8))]
struct Words<const N: usize>([u32; N]);
fn call<const N: usize>(f: &File, request: u32, arg: &mut Words<N>) -> Result<()> {
    assert_eq!((request >> 16) & 0x3fff, N as u32 * 4);
    if unsafe { ioctl(f.as_raw_fd(), request as i32, arg.0.as_mut_ptr()) } < 0 {
        let e = io::Error::last_os_error();
        return Err(io::Error::other(format!(
            "ioctl={request:x} code={}",
            e.raw_os_error().unwrap_or(0)
        )));
    }
    Ok(())
}

struct Entity {
    id: u32,
    dev: u64,
}
impl Entity {
    fn open(&self, video: bool) -> Result<File> {
        let prefix = if video { "video" } else { "v4l-subdev" };
        for i in 0..64 {
            let name = format!("/dev/{prefix}{i}");
            if fs::metadata(&name).is_ok_and(|m| m.rdev() == self.dev) {
                return File::options()
                    .read(true)
                    .write(true)
                    .custom_flags(0x800)
                    .open(name);
            }
        }
        Err(io::Error::other("node"))
    }
}

fn graph(media: &File) -> Result<[Entity; 5]> {
    let mut found = [const { None }; 5];
    let mut id = 0;
    for _ in 0..128 {
        let mut desc = Words([0; 64]);
        desc.0[0] = id | 0x80000000;
        call(media, 0xc1007c01, &mut desc)?;
        id = desc.0[0];
        let name: [u8; 32] = unsafe {
            std::mem::transmute::<[u32; 8], _>(<[u32; 8]>::try_from(&desc.0[1..9]).unwrap())
        };
        let name = name.split(|&i| i == 0).next().unwrap();
        let slot = match name {
            b"msm_csiphy0" => 1,
            b"msm_csid0" => 2,
            b"msm_vfe0_rdi0" => 3,
            b"msm_vfe0_video0" => 4,
            n if n.starts_with(b"imx519 ") && n.ends_with(b"-001a") => 0,
            _ => continue,
        };
        let major = desc.0[18];
        let minor = desc.0[19];
        if major != 81 || minor >= 256 || found[slot].is_some() {
            return Err(io::Error::other(format!(
                "entity={slot} dev={major}.{minor}"
            )));
        }
        found[slot] = Some(Entity {
            id,
            dev: ((major << 8) | minor) as u64,
        });
        if found.iter().all(Option::is_some) {
            return Ok(found.map(Option::unwrap));
        }
    }
    Err(io::Error::other("graph"))
}

struct Route {
    media: File,
    links: Vec<Words<13>>,
}
impl Route {
    fn enable(&mut self, src: &Entity, sink: &Entity) -> Result<()> {
        let mut link = Words([0; 13]);
        link.0[0] = src.id;
        link.0[1] = 1;
        link.0[5] = sink.id;
        link.0[10] = 1;
        call(&self.media, 0xc0347c03, &mut link)?;
        self.links.push(link);
        Ok(())
    }
}
impl Drop for Route {
    fn drop(&mut self) {
        for link in self.links.iter_mut().rev() {
            link.0[10] = 0;
            let _ = call(&self.media, 0xc0347c03, link);
        }
    }
}

impl Mode {
    // C-PHY mode registers in the pinned IMX519 driver. The 30 fps
    // table uses 2476 lines, the full-array table uses 3572.
    fn vblank(self) -> u32 {
        (match self {
            Self::Preview => 0x09ac,
            Self::Native => 0x0df4,
        }) - self.size().1 as u32
    }

    // Meter in full-array lines so the flash threshold and integration
    // time survive a switch between the two different line lengths.
    fn lines(self, native: u32) -> u32 {
        match self {
            Self::Preview => (native * 0x4200 + 0x2412 / 2) / 0x2412,
            Self::Native => native,
        }
    }
}

fn format(f: &File, mode: Mode) -> Result<()> {
    let (width, height) = mode.size();
    let mut fmt = Words([0; 22]);
    // ACTIVE, SRGGB10_1X10, V4L2_FIELD_NONE. Sink formats propagate to source.
    fmt.0[..6].copy_from_slice(&[1, 0, width as u32, height as u32, 0x300f, 1]);
    call(f, 0xc0585605, &mut fmt)?;
    check(
        fmt.0[2..5] == [width as u32, height as u32, 0x300f],
        "bayer",
    )
}

fn control(sensor: &File, id: u32, value: u32) -> Result<()> {
    call(sensor, 0xc008561c, &mut Words([id, value]))
}

struct Mapping {
    base: *mut u8,
    len: usize,
}
impl Drop for Mapping {
    fn drop(&mut self) {
        unsafe {
            munmap(self.base, self.len);
        }
    }
}

fn buffer(video: &File, request: u32, index: u32) -> Result<(Words<22>, Words<16>)> {
    let mut plane = Words([0; 16]);
    let mut buf = Words([0; 22]);
    buf.0[0] = index;
    buf.0[1] = MPLANE;
    buf.0[15] = MMAP;
    let ptr = plane.0.as_mut_ptr() as usize;
    buf.0[16] = ptr as u32;
    buf.0[17] = (ptr >> 32) as u32;
    buf.0[18] = 1;
    call(video, request, &mut buf)?;
    Ok((buf, plane))
}

// VB2 can return a damaged buffer without failing the stream. Never
// dereference malformed planes or substitute a later flash exposure.
fn payload(
    mode: Mode,
    flags: u32,
    offset: u32,
    used: usize,
    required: usize,
    len: usize,
) -> Result<bool> {
    check(offset == 0 && used <= len && required <= len, "plane")?;
    let complete = flags & 64 == 0 && used >= required;
    check(complete || mode == Mode::Preview, "payload")?;
    Ok(complete)
}

pub struct Camera {
    video: File,
    buffers: Vec<Mapping>,
    sensor: File,
    path: [File; 3],
    _route: Route,
    mode: Mode,
    native_stride: Option<usize>,
    base: u32,
    last: Option<(u32, u64)>,
    stride: usize,
    streaming: bool,
    dropped: u32,
}

impl Camera {
    pub fn open() -> Result<Self> {
        let media = File::options().read(true).write(true).open("/dev/media0")?;
        // The media controller exists before the asynchronous notifier
        // registers the subdevice nodes. Never set links on a partial graph.
        for _ in 0..40 {
            if std::path::Path::new("/dev/v4l-subdev0").exists() {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(25));
        }
        let [sensor, phy, csid, vfe, output] = graph(&media).inspect_err(|_| {
            for driver in ["imx371", "imx376", "imx519"] {
                let bound =
                    fs::read_dir(format!("/sys/bus/i2c/drivers/{driver}")).is_ok_and(|entries| {
                        entries
                            .flatten()
                            .any(|e| e.file_name().as_encoded_bytes().contains(&b'-'))
                    });
                println!("DRIVER camera sensor={driver} bound={}", bound as u8);
            }
        })?;
        let mut route = Route {
            media,
            links: Vec::new(),
        };
        route.enable(&phy, &csid)?;
        route.enable(&csid, &vfe)?;
        Ok(Self {
            video: output.open(true)?,
            buffers: Vec::new(),
            sensor: sensor.open(false)?,
            path: [phy.open(false)?, csid.open(false)?, vfe.open(false)?],
            _route: route,
            mode: Mode::Preview,
            native_stride: None,
            base: 0,
            last: None,
            stride: 0,
            streaming: false,
            dropped: 0,
        })
    }

    pub fn start(&mut self, mode: Mode, exposure: (u32, u32)) -> Result<()> {
        if self.streaming {
            if self.mode == mode {
                return Ok(());
            }
            // Keep links active, but release the old VB2 queue before
            // changing any pad. REQBUFS(0) requires all mappings gone.
            call(&self.video, 0x40045613, &mut Words([MPLANE]))?;
            self.streaming = false;
            self.buffers.clear();
            call(&self.video, 0xc0145608, &mut Words([0, MPLANE, MMAP, 0, 0]))?;
            // VFE restarts its buffer sequence at zero on STREAMON.
            self.base = self.last.map_or(0, |(seq, _)| seq.saturating_add(1));
        }
        self.mode = mode;
        let (width, height) = mode.size();
        format(&self.sensor, mode)?;
        control(&self.sensor, VBLANK, mode.vblank())?;
        self.exposure(exposure.0, exposure.1)?;
        for pad in &self.path {
            format(pad, mode)?;
        }
        let video = &self.video;
        let mut fmt = Words([0; 52]);
        let fourcc = u32::from_le_bytes(*b"pRAA");
        fmt.0[0] = MPLANE;
        fmt.0[2..6].copy_from_slice(&[width as u32, height as u32, fourcc, 1]);
        call(video, 0xc0d05605, &mut fmt)?;
        let stride = fmt.0[8] as usize;
        check(
            fmt.0[2..5] == [width as u32, height as u32, fourcc]
                && fmt.0[47] & 255 == 1
                && (width * 5 / 4..=(width * 5 / 4).next_multiple_of(512)).contains(&stride),
            "capture-format",
        )?;
        let mut req = Words([4, MPLANE, MMAP, 0, 0]);
        call(video, 0xc0145608, &mut req)?;
        check((3..=8).contains(&req.0[0]), "buffers")?;
        self.stride = stride;
        for i in 0..req.0[0] {
            let (_, plane) = buffer(&self.video, 0xc0585609, i)?;
            let len = plane.0[1] as usize;
            check((stride * height..=24 << 20).contains(&len), "length")?;
            let base = unsafe {
                mmap(
                    null_mut(),
                    len,
                    3,
                    1,
                    self.video.as_raw_fd(),
                    plane.0[2] as i64,
                )
            };
            if base as isize == -1 {
                return Err(io::Error::last_os_error());
            }
            self.buffers.push(Mapping { base, len });
            buffer(&self.video, 0xc058560f, i)?;
        }
        call(&self.video, 0x40045612, &mut Words([MPLANE]))?;
        self.streaming = true;
        if mode == Mode::Native {
            if let Some(expected) = self.native_stride {
                check(expected == stride, "native-stride")?;
            } else {
                self.native_stride = Some(stride);
                println!("DRIVER camera raw={width}x{height} stride={stride} raw10=1");
            }
        }
        #[cfg(probe)]
        println!(
            "DRIVER camera stream={width}x{height} stride={stride} base={}",
            self.base
        );
        Ok(())
    }
    pub fn exposure(&self, lines: u32, gain: u32) -> Result<()> {
        control(&self.sensor, EXPOSURE, self.mode.lines(lines))?;
        control(&self.sensor, GAIN, gain)
    }
    pub fn read(
        &mut self,
        timeout_ms: i32,
        process: impl FnOnce(&[u8], usize, u64),
    ) -> Result<u32> {
        let mut fd = PollFd {
            fd: self.video.as_raw_fd(),
            events: 1,
            revents: 0,
        };
        let deadline =
            std::time::Instant::now() + std::time::Duration::from_millis(timeout_ms as u64);
        // The initial pipeline negotiation can hold the consumer for
        // several frames. Skip queued old previews instead of bursting
        // them into the live pad. Bound all waits to the original deadline
        // and all dequeues to one buffer pool, including error buffers.
        for remaining in (0..self.buffers.len()).rev() {
            loop {
                let wait = deadline
                    .saturating_duration_since(std::time::Instant::now())
                    .as_micros()
                    .div_ceil(1000) as i32;
                let n = unsafe { poll(&mut fd, 1, wait) };
                if n < 0
                    && wait > 0
                    && io::Error::last_os_error().kind() == io::ErrorKind::Interrupted
                {
                    continue;
                }
                check(n == 1 && fd.revents & 1 != 0, "poll")?;
                break;
            }
            let (buf, plane) = buffer(&self.video, 0xc0585611, 0)?;
            let i = buf.0[0];
            let mapping = self
                .buffers
                .get(i as usize)
                .ok_or_else(|| io::Error::other("index"))?;
            let used = plane.0[0] as usize;
            if !payload(
                self.mode,
                buf.0[3],
                plane.0[4],
                used,
                self.stride * self.mode.size().1,
                mapping.len,
            )? {
                buffer(&self.video, 0xc058560f, i)?;
                self.dropped += 1;
                continue;
            }
            // v4l2_buffer.timestamp at byte 24, a pair of arm64 longs.
            let seconds = u64::from(buf.0[6]) | (u64::from(buf.0[7]) << 32);
            let usec = u64::from(buf.0[8]) | (u64::from(buf.0[9]) << 32);
            check(
                buf.0[3] & 0xe000 == 0x2000 && usec < 1_000_000 && seconds < u32::MAX as u64,
                "clock",
            )?;
            let at = seconds * 1_000_000 + usec;
            let seq = self
                .base
                .checked_add(buf.0[14])
                .ok_or_else(|| io::Error::other("sequence"))?;
            check(self.last.is_none_or(|(n, t)| seq > n && at > t), "sequence")?;
            self.last = Some((seq, at));
            if self.mode == Mode::Preview
                && remaining > 0
                && unsafe { poll(&mut fd, 1, 0) } == 1
                && fd.revents & 1 != 0
            {
                buffer(&self.video, 0xc058560f, i)?;
                continue;
            }
            // The driver owns the mapping again immediately after QBUF.
            process(
                unsafe { std::slice::from_raw_parts(mapping.base, used) },
                self.stride,
                at,
            );
            buffer(&self.video, 0xc058560f, i)?;
            return Ok(seq);
        }
        Err(io::Error::other("empty queue"))
    }
}
impl Drop for Camera {
    fn drop(&mut self) {
        if self.dropped != 0 {
            println!("DRIVER camera damaged={}", self.dropped);
        }
        if self.streaming {
            let _ = call(&self.video, 0x40045613, &mut Words([MPLANE]));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn skip_only_recoverable_live_buffers() {
        for mode in [Mode::Preview, Mode::Native] {
            assert!(payload(mode, 0, 0, 128, 128, 160).unwrap());
            assert!(payload(mode, 64, 0, 161, 128, 160).is_err());
            assert!(payload(mode, 0, 4, 128, 128, 160).is_err());
            assert!(payload(mode, 0, 0, 128, 192, 160).is_err());
        }
        for (flags, used) in [(64, 128), (0, 0), (0, 127)] {
            assert!(!payload(Mode::Preview, flags, 0, used, 128, 160).unwrap());
            assert!(payload(Mode::Native, flags, 0, used, 128, 160).is_err());
        }
    }
    #[test]
    fn full_field_timing_and_exposure() {
        assert_eq!(Mode::Preview.size(), (2328, 1748));
        assert_eq!(Mode::Native.size(), (4656, 3496));
        assert_eq!(Mode::Preview.vblank(), 728);
        assert_eq!(Mode::Native.vblank(), 76);
        for lines in 20..=1150 {
            assert_eq!(Mode::Native.lines(lines), lines);
            let binned = Mode::Preview.lines(lines);
            assert!((20..=1748 + Mode::Preview.vblank() - 32).contains(&binned));
            assert!((binned * 9234).abs_diff(lines * 16896) <= 9234 / 2);
        }
    }
}

// The pinned fajita DT describes the unused main_cam_vaf switch but no
// V4L2 lens entity. Its input rail is shared with the streaming IMX519.
// Do not touch the OIS supply, the secondary camera or any PMIC register.
pub mod lens {
    use super::*;
    use std::os::fd::FromRawFd;
    use std::path::{Path, PathBuf};
    use std::time::Duration;

    const DT: &str = "/sys/firmware/devicetree/base";
    const SWITCH: &str = "main-cam-vaf-regulator";
    const FIXED: &str = "/sys/bus/platform/drivers/reg-fixed-voltage";
    const CCI: &str = "soc@0/cci@ac4a000/i2c-bus@0";

    fn regulator(name: &str) -> Result<PathBuf> {
        for entry in fs::read_dir("/sys/class/regulator")? {
            let dir = entry?.path();
            if fs::read_to_string(dir.join("name")).is_ok_and(|s| s.trim() == name) {
                return Ok(dir);
            }
        }
        Err(io::Error::other("regulator"))
    }
    fn idle() -> Result<()> {
        let supply = regulator("main_cam_vaf")?;
        check(
            fs::read_to_string(supply.join("state"))?.trim() == "disabled"
                && fs::read_to_string(supply.join("num_users"))?.trim() == "0"
                && fs::read_to_string(supply.join("microvolts"))?.trim() == "2800000",
            "vaf-busy",
        )?;
        let node = Path::new(DT).join(SWITCH);
        let tlmm = Path::new(DT).join("soc@0/pinctrl@3400000");
        let gpio = fs::read(node.join("gpio"))?;
        check(
            fs::canonicalize(Path::new(FIXED).join(SWITCH).join("of_node"))? == node
                && gpio.len() == 12
                && gpio[..4] == fs::read(tlmm.join("phandle"))?
                && gpio[4..] == [0, 0, 0, 31, 0, 0, 0, 0]
                && node.join("enable-active-high").exists()
                && !node.join("phandle").exists(),
            "vaf-node",
        )
    }

    fn chip() -> Result<File> {
        for n in 0..16 {
            let Ok(f) = File::open(format!("/dev/gpiochip{n}")) else {
                continue;
            };
            let mut info = Words([0; 17]);
            call(&f, 0x8044b401, &mut info)?;
            let label = info.0[8..16]
                .iter()
                .flat_map(|v| v.to_ne_bytes())
                .take_while(|&v| v != 0);
            if label.eq(b"3400000.pinctrl".iter().copied()) && info.0[16] > 31 {
                return Ok(f);
            }
        }
        Err(io::Error::other("tlmm"))
    }

    fn set(line: &File, high: bool) -> Result<()> {
        let value = high as u32;
        call(line, 0xc010b40f, &mut Words([value, 0, 1, 0]))?;
        let mut values = Words([0, 0, 1, 0]);
        call(line, 0xc010b40e, &mut values)?;
        check(values.0[0] == value, "gpio-level")
    }

    struct Power {
        line: Option<File>,
        pm: PathBuf,
    }
    impl Power {
        fn on(pm: PathBuf) -> Result<Self> {
            let controller = chip()?;
            check(
                fs::read_to_string(regulator("main_cam_vana")?.join("state"))?.trim() == "enabled",
                "vana",
            )?;
            idle()?;
            // Keep the shared sensor rails powered through STREAMOFF
            // during a shutter. Restore runtime PM after releasing VAF.
            check(fs::read_to_string(&pm)?.trim() == "auto", "sensor-pm")?;
            fs::write(Path::new(FIXED).join("unbind"), SWITCH)?;
            let mut guard = Self { line: None, pm };
            fs::write(&guard.pm, "on")?;
            // GPIO_V2_GET_LINE_IOCTL, one output initially low.
            let mut request = Words([0; 148]);
            request.0[0] = 31;
            request.0[64] = u32::from_ne_bytes(*b"vaf\0");
            request.0[72] = 1 << 3;
            request.0[140] = 1;
            call(&controller, 0xc250b407, &mut request)?;
            let fd = request.0[147] as i32;
            check(fd >= 0, "line")?;
            let line = guard.line.insert(unsafe { File::from_raw_fd(fd) });
            set(line, true)?;
            std::thread::sleep(Duration::from_millis(12));
            Ok(guard)
        }
    }
    impl Drop for Power {
        fn drop(&mut self) {
            let low = self
                .line
                .take()
                .is_none_or(|line| set(&line, false).is_ok());
            let bound = fs::write(Path::new(FIXED).join("bind"), SWITCH).is_ok() && idle().is_ok();
            let auto = fs::write(&self.pm, "auto").is_ok()
                && fs::read_to_string(&self.pm).is_ok_and(|v| v.trim() == "auto");
            println!(
                "DRIVER camera focus_off={} restored={} pm={}",
                low as u8, bound as u8, auto as u8
            );
            if !(low && bound && auto) {
                println!("DRIVER camera error=focus-restore");
            }
        }
    }
    fn bus() -> Result<(File, PathBuf)> {
        let target = Path::new(DT).join(CCI);
        for dev in fs::read_dir("/sys/bus/i2c/drivers/imx519")? {
            let dev = dev?;
            let name = dev.file_name();
            let Some(bus) = name
                .to_str()
                .and_then(|v| v.strip_suffix("-001a"))
                .and_then(|v| v.parse::<u32>().ok())
            else {
                continue;
            };
            let controller = PathBuf::from(format!("/sys/bus/i2c/devices/i2c-{bus}"));
            check(
                fs::canonicalize(dev.path().join("of_node"))? == target.join("camera@1a")
                    && fs::canonicalize(controller.join("of_node"))? == target
                    && fs::read_to_string(controller.join("name"))?.trim() == "Qualcomm-CCI",
                "cci",
            )?;
            let file = File::options()
                .read(true)
                .write(true)
                .open(format!("/dev/i2c-{bus}"))?;
            return Ok((file, dev.path().join("power/control")));
        }
        Err(io::Error::other("cci-missing"))
    }
    fn select(f: &File, address: i32) -> Result<()> {
        // I2C_SLAVE respects existing client ownership.
        if unsafe { ioctl(f.as_raw_fd(), 0x0703, address) } < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }
    fn read<const N: usize>(mut f: &File, reg: u8) -> Result<[u8; N]> {
        use std::io::{Read, Write};
        let mut b = [0; N];
        check(f.write(&[reg])? == 1 && f.read(&mut b)? == N, "read")?;
        Ok(b)
    }
    fn calibration(mut f: &File) -> Result<Range> {
        use std::io::{Read, Write};
        // The main camera's CAT24C64 stores its two AF endpoints at
        // 0x24 and 0x26. Select the read address without any data bytes.
        select(f, 0x50)?;
        let mut b = [0; 4];
        check(
            f.write(&[0, 0x24])? == 2 && f.read(&mut b)? == 4,
            "calibration",
        )?;
        Range::decode(b)
    }

    struct Range {
        far: u16,
        near: u16,
    }
    impl Range {
        fn decode(b: [u8; 4]) -> Result<Self> {
            let near = u16::from_le_bytes([b[0], b[1]]);
            let far = u16::from_le_bytes([b[2], b[3]]);
            check(
                far > 0 && near < 2048 && (64..=1500).contains(&near.saturating_sub(far)),
                "travel",
            )?;
            Ok(Self { far, near })
        }
        fn target(&self, pos: u16) -> u16 {
            self.far
                + ((u32::from(self.near - self.far) * u32::from(pos.min(1024)) + 512) / 1024) as u16
        }
    }
    pub struct Lens {
        f: File,
        _power: Power,
        range: Range,
        pub position: u16,
        until: u64,
    }
    impl Lens {
        pub fn open() -> Result<Self> {
            check(
                fs::read(Path::new(DT).join("compatible"))?.starts_with(b"oneplus,fajita\0"),
                "model",
            )?;
            let (f, pm) = bus()?;
            let power = Power::on(pm)?;
            let range = calibration(&f)?;
            // Liteon IMX519 SA3103 on CCI0. The IMX376K actuator is on
            // another bus. Do not try other addresses on a mismatch.
            select(&f, 0x0c)?;
            let [state] = read::<1>(&f, 0x81)?;
            check(
                state == 0 && read::<1>(&f, 0x82)? == [0] && read::<1>(&f, 0x83)? == [0],
                "sa-state",
            )?;
            let mut lens = Self {
                f,
                _power: power,
                range,
                position: 0,
                until: 0,
            };
            // Enable the servo, then write the big-endian target to
            // 0x82/0x83. The normalized search spans the EEPROM range.
            lens.write(&[0x81, 1])?;
            lens.move_to(0)?;
            #[cfg(probe)]
            {
                // Verify a short reversible step even if no scene is
                // visible. A target echo alone cannot establish focus.
                std::thread::sleep(Duration::from_millis(25));
                lens.move_to(64)?;
                std::thread::sleep(Duration::from_millis(25));
                lens.verify()?;
                lens.move_to(0)?;
                println!(
                    "DRIVER camera focus_sa3103=1 range={} step={} return=1",
                    lens.range.near - lens.range.far,
                    lens.range.target(64) - lens.range.far
                );
            }
            Ok(lens)
        }
        fn write(&self, data: &[u8]) -> Result<()> {
            use std::io::Write;
            check((&self.f).write(data)? == data.len(), "actuator-write")
        }
        pub fn verify(&self) -> Result<()> {
            let [hi] = read::<1>(&self.f, 0x82)?;
            let [lo] = read::<1>(&self.f, 0x83)?;
            #[cfg(probe)]
            if u16::from_be_bytes([hi, lo]) != self.range.target(self.position) {
                println!(
                    "DRIVER camera focus_target={} read={}",
                    self.range.target(self.position),
                    u16::from_be_bytes([hi, lo])
                );
            }
            check(
                u16::from_be_bytes([hi, lo]) == self.range.target(self.position),
                "target",
            )
        }
        pub fn move_to(&mut self, pos: u16) -> Result<()> {
            let [hi, lo] = self.range.target(pos).to_be_bytes();
            self.write(&[0x82, hi, lo])?;
            self.position = pos;
            self.until = crate::flash::monotonic_us()? + 60_000;
            self.verify()
        }
        pub fn settled(&self, at: u64) -> bool {
            at >= self.until
        }
        pub fn before_capture(&self) -> Result<()> {
            // Do not switch modes mid-step. This wait is bounded by a
            // single settling interval and happens before flash arming.
            let left = self.until.saturating_sub(crate::flash::monotonic_us()?);
            if left > 0 {
                std::thread::sleep(Duration::from_micros(left.min(60_000)));
            }
            Ok(())
        }
    }

    #[test]
    fn reject_bad_calibration_and_bound_all_targets() {
        for bad in [
            [0; 4],
            [255; 4],
            [0, 1, 0, 2],
            [0, 2, 0, 2],
            [1, 2, 0, 2],
            [0, 8, 0, 1],
        ] {
            assert!(Range::decode(bad).is_err());
        }
        let r = Range::decode([0, 3, 0, 1]).unwrap();
        assert_eq!(
            (r.target(0), r.target(512), r.target(1024)),
            (256, 512, 768)
        );
        for p in 1..=u16::MAX {
            assert!((r.target(p - 1)..=768).contains(&r.target(p)));
        }
    }
}

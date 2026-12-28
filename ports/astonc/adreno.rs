// SPDX-License-Identifier: GPL-2.0-only
//! Probe the separate MSM render device after AA551 scanout is live.
use std::fs::{self, File, OpenOptions};
use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt};
use std::path::Path;

#[repr(C)]
struct Param {
    pipe: u32,
    param: u32,
    value: u64,
    len: u32,
    pad: u32,
}
const _: () = assert!(size_of::<Param>() == 24);
unsafe extern "C" {
    fn ioctl(fd: i32, request: i32, ...) -> i32;
}

fn is_fd740(value: u64) -> bool {
    // The upper word carries the speed bin on newer MSM drivers.
    value as u32 == 0x43050a01
}

// Keep device addresses and log contents off ACM. Preserve only a failure class.
fn diagnosis(default: u8) -> u8 {
    let Ok(mut log) = OpenOptions::new()
        .read(true)
        .custom_flags(0x800)
        .open("/dev/kmsg")
    else {
        return default;
    };
    let mut result = default;
    let mut row = [0u8; 8192];
    for _ in 0..4096 {
        let Ok(n) = log.read(&mut row) else { break };
        if n == 0 {
            break;
        }
        let s = String::from_utf8_lossy(&row[..n]).to_ascii_lowercase();
        if s.contains("unhandled context fault") {
            return 51;
        }
        if !(s.contains("fail")
            || s.contains("error")
            || s.contains("timeout")
            || s.contains("timed out"))
        {
            continue;
        }
        if s.contains("zap") || s.contains("pas auth") {
            return 52;
        } else if s.contains("gmu") || s.contains("hfi") {
            result = 53;
        } else if s.contains("a740") || s.contains("adreno") {
            result = 54;
        }
    }
    result
}

pub fn open() -> Result<File, u8> {
    const DEVICE: &str = "/sys/bus/platform/devices/3d00000.gpu";
    const RENDER: &str = "/dev/dri/renderD128";
    if Path::new(RENDER).exists() || Path::new(DEVICE).join("driver").exists() {
        return Err(40);
    }
    fs::write("/sys/bus/platform/drivers_probe", b"3d00000.gpu").map_err(|_| diagnosis(41))?;
    let platform = fs::canonicalize(DEVICE).map_err(|_| 42)?;
    let device = fs::canonicalize("/sys/class/drm/renderD128/device").map_err(|_| diagnosis(43))?;
    if device != platform
        || !fs::read_link(device.join("driver")).is_ok_and(|p| p.ends_with("adreno"))
        || !device.join("iommu_group").exists()
        || !fs::read_to_string("/sys/class/drm/renderD128/dev").is_ok_and(|s| s.trim() == "226:128")
    {
        return Err(44);
    }
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(0x20000)
        .open(RENDER)
        .map_err(|_| diagnosis(45))?;
    let meta = file.metadata().map_err(|_| 46)?;
    if !meta.file_type().is_char_device() || meta.rdev() != (226 << 8 | 128) {
        return Err(46);
    }
    let mut query = Param {
        pipe: 0x10,
        param: 3,
        value: 0,
        len: 0,
        pad: 0,
    };
    // Linux 7.3.9 DRM_IOCTL_MSM_GET_PARAM, MSM_PIPE_3D0, MSM_PARAM_CHIP_ID.
    if unsafe { ioctl(file.as_raw_fd(), 0xc0186440u32 as i32, &mut query) } != 0 {
        return Err(diagnosis(47));
    }
    if !is_fd740(query.value) {
        return Err(48);
    }
    Ok(file)
}

#[cfg(test)]
#[test]
fn chip_and_speed_bin() {
    assert!(is_fd740(0x43050a01));
    assert!(is_fd740(0x12_43050a01));
    assert!(!is_fd740(0x43050c01));
    assert!(!is_fd740(0x06030001));
}

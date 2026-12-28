// SPDX-License-Identifier: GPL-2.0-only
//! Linux evdev and uinput bindings for a single, locally attached S3910.
use std::fs::{self, File, OpenOptions, Permissions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt, chown, symlink};
use std::path::{Path, PathBuf};
use std::thread::sleep;
use std::time::{Duration, Instant};

use super::mtev;
use super::routing::{Evidence, PanelState, SLOT, SLOTS, TRACKING, X, X_MAX, Y, Y_MAX};
use super::touch::{Action, NONE};
use super::{HEADER, LENGTH, OUTPUT, Session};

const NODE: &str = "/dev/input/pr13-touch";
const NONBLOCK: i32 = 0x800;
const EVENT: usize = 24; // arm64 input_event with two 64-bit timeval fields
const CODES: [(u16, u16); 9] = [
    (1, 0x14a),
    (3, 0),
    (3, 1),
    (3, X),
    (3, Y),
    (3, 0x30),
    (3, TRACKING),
    (0, 2),
    (0, 0),
];

unsafe extern "C" {
    fn ioctl(fd: i32, request: i32, ...) -> i32;
}

fn op(rc: i32) -> io::Result<()> {
    if rc < 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

fn set(file: &File, code: u32, value: i32) -> io::Result<()> {
    op(unsafe { ioctl(file.as_raw_fd(), (0x40045500 | code) as i32, value) })
}

fn query<const N: usize>(file: &File, key: u16) -> io::Result<[u8; N]> {
    let mut data = [0; N];
    let request = 0x8000_0000u32 | (N as u32) << 16 | key as u32;
    op(unsafe { ioctl(file.as_raw_fd(), request as i32, data.as_mut_ptr()) })?;
    Ok(data)
}

fn axis(file: &File, code: u16, max: i32) -> io::Result<i32> {
    let b = query::<24>(file, 0x4540 + code)?;
    let [value, min, hi] = words(&b[..12]);
    if (min, hi) != (0, max) || !(0..=max).contains(&value) {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(value)
}

fn words<const N: usize>(data: &[u8]) -> [i32; N] {
    std::array::from_fn(|i| i32::from_le_bytes(data[i * 4..i * 4 + 4].try_into().unwrap()))
}

fn event_node(sysname: &str) -> Option<PathBuf> {
    if !digits(sysname.strip_prefix("input")?) {
        return None;
    }
    for _ in 0..25 {
        for id in 0..32 {
            let name = format!("event{id}");
            let event = Path::new("/dev/input").join(&name);
            if Path::new("/sys/class/input")
                .join(sysname)
                .join(&name)
                .exists()
                && event.exists()
            {
                return Some(event);
            }
        }
        sleep(Duration::from_millis(10));
    }
    None
}

fn digits(text: &str) -> bool {
    (1..=4).contains(&text.len()) && text.bytes().all(|v| v.is_ascii_digit())
}

pub struct Panel {
    fd: File,
    node: PathBuf,
    frame: mtev::Frame,
}

impl Panel {
    pub fn create() -> io::Result<Self> {
        let fd = OpenOptions::new()
            .write(true)
            .custom_flags(NONBLOCK)
            .open("/dev/uinput")?;
        for (op, value) in [(100, 3), (100, 1), (101, 0x14a), (110, 1)] {
            set(&fd, op, value)?;
        }
        // Xorg scales against the extent, including the upper endpoint.
        // Match the PR1.3 mtev event axes from the paired panel adapter.
        for (code, maximum) in [
            (0, 854),
            (1, 480),
            (X, 854),
            (Y, 480),
            (TRACKING, 9),
            (0x30, 863),
        ] {
            set(&fd, 103, code as i32)?;
            let setup: [i32; 7] = [code as i32, 0, 0, maximum, 0, 0, 0];
            op(unsafe { ioctl(fd.as_raw_fd(), 0x401c5504, setup.as_ptr()) })?;
        }
        let mut setup = [0u8; 92];
        setup[..2].copy_from_slice(&6u16.to_le_bytes()); // BUS_VIRTUAL
        setup[8..23].copy_from_slice(b"Harmattan touch");
        op(unsafe { ioctl(fd.as_raw_fd(), 0x405c5503, setup.as_ptr()) })?;
        op(unsafe { ioctl(fd.as_raw_fd(), 0x5501, 0) })?;
        let bytes = query::<32>(&fd, 0x552c)?;
        let name = std::str::from_utf8(&bytes).map_err(|_| io::ErrorKind::InvalidData)?;
        let node = event_node(name.trim_end_matches('\0')).ok_or(io::ErrorKind::NotFound)?;
        fs::set_permissions(&node, Permissions::from_mode(0o600))?;
        chown(&node, Some(1000), Some(1000))?;
        symlink(&node, NODE)?;
        // Same repr(C) as mtev.h. All-zero means Button(0), value 0 and
        // count 0. No references or nonzero fields in this private ABI.
        const _: () = assert!(size_of::<mtev::Frame>() == 292 && align_of::<mtev::Frame>() == 4);
        Ok(Self {
            fd,
            node,
            frame: unsafe { std::mem::zeroed() },
        })
    }

    pub fn opened_by(&self, pid: u32) -> bool {
        fs::read_dir(format!("/proc/{pid}/fd")).is_ok_and(|mut dir| {
            dir.any(|e| e.is_ok_and(|row| fs::read_link(row.path()).is_ok_and(|p| p == self.node)))
        })
    }

    pub fn forward(&mut self, state: &PanelState, a: Action) -> io::Result<()> {
        let span = self.frame.report(Some(&state.contacts), a);
        let at = span.first as usize;
        let count = span.len as usize;
        if count == 0 || at + count > 36 {
            return Err(io::ErrorKind::InvalidData.into());
        }
        // mtev::Frame is 36 pairs of repr(u32) field and signed value,
        // followed by a count. Read only the span returned by the producer.
        let pairs = unsafe {
            std::slice::from_raw_parts((&raw const self.frame).cast::<[u32; 2]>().add(at), count)
        };
        let mut data = [0; 36 * EVENT];
        for (out, &[field, value]) in data.chunks_exact_mut(EVENT).zip(pairs) {
            let &(ty, code) = CODES
                .get(field as usize)
                .ok_or(io::ErrorKind::InvalidData)?;
            out[16..18].copy_from_slice(&ty.to_le_bytes());
            out[18..20].copy_from_slice(&code.to_le_bytes());
            out[20..24].copy_from_slice(&value.to_le_bytes());
        }
        let n = count * EVENT;
        if self.fd.write(&data[..n])? != n {
            return Err(io::ErrorKind::WriteZero.into());
        }
        Ok(())
    }
}

fn spi_node() -> Option<(String, PathBuf)> {
    let mut devices = fs::read_dir("/sys/bus/spi/devices").ok()?.filter_map(|e| {
        let item = e.ok()?;
        let name = item.file_name().into_string().ok()?;
        if !digits(name.strip_prefix("spi")?.strip_suffix(".0")?) {
            return None;
        }
        let path = item.path().canonicalize().ok()?;
        let of = path.join("of_node").canonicalize().ok()?;
        (of == Path::new(
            "/sys/firmware/devicetree/base/soc@0/geniqup@ac0000/spi@a90000/synaptics_tcm_hbp@0",
        ) && !path.join("driver").exists())
        .then_some((name, path))
    });
    let one = devices.next()?;
    devices.next().is_none().then_some(one)
}

fn evdev(path: &Path) -> Option<File> {
    let mut matches = (0..32).filter_map(|i| {
        let dir = format!("/sys/class/input/event{i}/device");
        let node = fs::canonicalize(&dir).ok()?;
        if !node.starts_with(path)
            || fs::read_to_string(node.join("name")).ok()?.trim() != "touchpanel"
        {
            return None;
        }
        OpenOptions::new()
            .read(true)
            .custom_flags(NONBLOCK)
            .open(format!("/dev/input/event{i}"))
            .ok()
    });
    let one = matches.next()?;
    matches.next().is_none().then_some(one)
}

pub(crate) fn physical(e: &mut Evidence) -> Result<(File, PanelState), u8> {
    let (name, path) = spi_node().ok_or(1)?;
    e.flags |= 1;
    fs::write("/sys/bus/spi/drivers_probe", name).map_err(|_| 2)?;
    e.flags |= 2;
    if !fs::read_link(path.join("driver")).is_ok_and(|p| p.ends_with("synaptics_tcm_spi")) {
        return Err(2);
    }
    e.flags |= 4;
    let start = Instant::now();
    let fd = loop {
        if let Some(fd) = evdev(&path) {
            break fd;
        }
        if start.elapsed() >= Duration::from_secs(3) {
            return Err(3);
        }
        sleep(Duration::from_millis(20));
    };
    e.flags |= 8;
    let id = query::<8>(&fd, 0x4502).map_err(|_| 4)?;
    let props = query::<8>(&fd, 0x4509).map_err(|_| 4)?;
    if id[4..] != [1, 0, 1, 0] || props[0] & 2 == 0 {
        return Err(4);
    }
    e.flags |= 16;
    axis(&fd, X, X_MAX).map_err(|_| 4)?;
    axis(&fd, Y, Y_MAX).map_err(|_| 4)?;
    let state = PanelState::new(axis(&fd, SLOT, SLOTS - 1).map_err(|_| 4)?).ok_or(4)?;
    e.flags |= 32;
    Ok((fd, state))
}

pub fn forward(
    session: &mut Session,
    state: &mut PanelState,
    e: &mut Evidence,
    ty: u16,
    code: u16,
    value: i32,
) -> Result<(), u8> {
    let actions = state.apply(ty, code, value).ok_or(6)?;
    e.reports = state.reports;
    e.peak = state.peak;
    for a in actions {
        if a.kind == NONE {
            continue;
        }
        session.panel.forward(state, a).map_err(|_| 6)?;
        if !e.sent.sent(a) {
            return Err(6);
        }
    }
    Ok(())
}

pub fn observer() -> io::Result<File> {
    let mut file = File::open(OUTPUT)?;
    file.seek(SeekFrom::Start((HEADER.len() + LENGTH) as u64))?;
    Ok(file)
}

pub fn receive(file: &mut File, e: &mut Evidence) -> Result<(), u8> {
    let mut data = [0u8; 16 * 64];
    for _ in 0..8 {
        let n = file.read(&mut data).map_err(|_| 7)?;
        if n % 16 != 0 {
            return Err(7);
        }
        for sample in data[..n].chunks_exact(16) {
            if !e.qt.delivered(words(sample)) {
                return Err(7);
            }
        }
        if n < data.len() {
            break;
        }
    }
    Ok(())
}

fn count_irqs(text: &str) -> Option<u64> {
    // These IRQs belong to the driver's single threaded GPIO action.
    // Only retain an aggregate. No CPU, interrupt or input identifiers
    // are sent to the host. Reject truncated or shared lines.
    let mut lines = text.lines();
    let columns = lines.next()?.split_whitespace().count();
    if !(1..=8).contains(&columns) {
        return None;
    }
    let mut rows = lines.filter(|s| s.split_whitespace().last() == Some("synaptics_tcm_hbp"));
    let mut row = rows.next()?.split_whitespace();
    if rows.next().is_some() || !digits(row.next()?.strip_suffix(':')?) {
        return None;
    }
    let mut count = 0_u64;
    for _ in 0..columns {
        count += row.next()?.parse::<u32>().ok()? as u64;
    }
    let rest = row.collect::<Vec<_>>();
    (rest.len() >= 2 && !rest.iter().any(|s| s.contains(','))).then_some(count)
}

pub(crate) fn interrupts() -> Option<u64> {
    let mut text = String::new();
    File::open("/proc/interrupts")
        .ok()?
        .take(262145)
        .read_to_string(&mut text)
        .ok()?;
    (text.len() <= 262144).then(|| count_irqs(&text)).flatten()
}

fn capture(session: &mut Session, e: &mut Evidence, notify: &mut impl FnMut(u8)) -> Result<(), u8> {
    let (mut fd, mut state) = physical(e)?;
    let mut client = observer().map_err(|_| 7)?;
    let start = Instant::now();
    let mut quiet = start;
    let mut data = [0u8; EVENT * 128];
    let before = interrupts();
    notify(24);
    let mut announced = false;
    while start.elapsed() < Duration::from_secs(51) {
        if !session.alive() {
            return Err(5);
        }
        let n = match fd.read(&mut data) {
            Ok(n) if n > 0 && n % EVENT == 0 => {
                quiet = Instant::now();
                n
            }
            Err(err) if err.kind() == io::ErrorKind::WouldBlock => 0,
            _ => return Err(6),
        };
        for b in data[..n].chunks_exact(EVENT) {
            let ty = u16::from_le_bytes([b[16], b[17]]);
            let code = u16::from_le_bytes([b[18], b[19]]);
            let value = i32::from_le_bytes(b[20..].try_into().unwrap());
            forward(session, &mut state, e, ty, code, value)?;
        }
        receive(&mut client, e)?;
        if e.reports > 0 && !announced {
            notify(25);
            announced = true;
        }
        if n == 0 {
            if quiet.elapsed() >= Duration::from_millis(800) && e.enough() {
                break;
            }
            sleep(Duration::from_millis(2));
        }
    }
    e.irqs = before
        .and_then(|start| interrupts()?.checked_sub(start))
        .and_then(|v| u32::try_from(v).ok());
    if e.complete() && e.irqs.is_some_and(|x| x > 0) {
        Ok(())
    } else if e.reports == 0 {
        Err(8)
    } else {
        Err(9)
    }
}

pub fn observe(session: &mut Session, mut notify: impl FnMut(u8)) -> Evidence {
    let mut e = Evidence::default();
    e.stage = match capture(session, &mut e, &mut notify) {
        Ok(()) => 10,
        Err(step) => step,
    };
    e
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_count_one_complete_irq_action() {
        let line = "   CPU0  CPU1   CPU2\n  43:   5 1 0 pinctrl 25 Level synaptics_tcm_hbp\n";
        assert_eq!(count_irqs(line), Some(6));
        for bad in [
            line.replace(" 1 0 ", " 1 "),
            line.replace(" 1 ", " -1 "),
            line.replace("Level", "Level shared,"),
            line.repeat(2),
            line.replace("hbp", "hbp2"),
            String::new(),
        ] {
            assert_eq!(count_irqs(&bad), None);
        }
    }

    #[test]
    fn evdev_layout_and_device_names() {
        assert_eq!(words::<2>(&[2, 0, 0, 0, 0xff, 0xff, 0xff, 0xff]), [2, -1]);
        assert_eq!(EVENT, 24);
        assert_eq!(size_of::<mtev::Frame>(), 292);
        for good in ["0", "12", "1234"] {
            assert!(digits(good));
        }
        for bad in ["", "-1", "spi4", "0/0", "12\n", "30000"] {
            assert!(!digits(bad));
        }
    }
}

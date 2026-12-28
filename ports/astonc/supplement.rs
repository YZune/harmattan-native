// SPDX-License-Identifier: GPL-2.0-only
//! Receive one length-bounded byte sequence. Names, modes, lengths and both
//! SHA-256 digests are supplied exclusively by the built-in initramfs.
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::fs::{OpenOptionsExt, symlink};
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[repr(C)]
#[derive(Default)]
struct Termios {
    input: u32,
    output: u32,
    control: u32,
    local: u32,
    line: u8,
    cc: [u8; 19],
}
#[repr(C)]
struct Poll {
    fd: i32,
    events: i16,
    returned: i16,
}

unsafe extern "C" {
    fn ioctl(fd: i32, request: i32, ...) -> i32;
    fn poll(fds: *mut Poll, len: usize, ms: i32) -> i32;
    fn memfd_create(name: *const std::ffi::c_char, flags: u32) -> i32;
    fn fcntl(fd: i32, op: i32, value: i32) -> i32;
}

fn raw(port: &File) -> io::Result<()> {
    let mut attrs = Termios::default();
    let fd = port.as_raw_fd();
    if unsafe { ioctl(fd, 0x5401, &mut attrs) } != 0 {
        return Err(io::Error::last_os_error());
    }
    attrs.input = 0;
    attrs.output = 0;
    attrs.local = 0;
    attrs.control = (attrs.control & !0x170) | 0x8b0; // CS8 | CREAD | CLOCAL
    attrs.cc[6] = 1;
    attrs.cc[5] = 0;
    if unsafe { ioctl(fd, 0x5402, &mut attrs) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

pub fn memory() -> io::Result<File> {
    let fd = unsafe { memfd_create(c"astonc".as_ptr(), 3) };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: this is the sole owner of the new close-on-exec descriptor.
    Ok(unsafe { File::from_raw_fd(fd) })
}

pub fn seal(file: &File, readonly: bool) -> io::Result<()> {
    // F_ADD_SEALS: SEAL | SHRINK | GROW and optionally WRITE.
    if unsafe { fcntl(file.as_raw_fd(), 1033, if readonly { 15 } else { 7 }) } == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

struct Plan<'a> {
    bytes: usize,
    expanded: usize,
    digest: &'a str,
    hashes: [u8; 64],
    files: Vec<(&'a str, u32, u64)>,
}

fn number(s: &str, limit: usize) -> Option<usize> {
    let n = s.parse::<usize>().ok()?;
    (n <= limit && n.to_string() == s).then_some(n)
}

fn plan(text: &str) -> Option<Plan<'_>> {
    if text.len() > 512 * 1024 || !text.ends_with('\n') || !text.is_ascii() || text.contains('\r') {
        return None;
    }
    let mut lines = text.lines();
    let mut header = lines.next()?.split(' ');
    let bytes = number(header.next()?, 48 << 20)?;
    let expanded = number(header.next()?, 128 << 20)?;
    let digest = header.next()?;
    let raw = header.next()?;
    if bytes == 0 || expanded == 0 || header.next().is_some() {
        return None;
    }
    let mut hashes = [0u8; 64];
    for (part, hex) in hashes.chunks_exact_mut(32).zip([digest, raw]) {
        if hex.len() != 64 || !hex.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')) {
            return None;
        }
        for (j, n) in part.iter_mut().enumerate() {
            *n = u8::from_str_radix(&hex[2 * j..2 * j + 2], 16).ok()?;
        }
    }
    let mut files = Vec::new();
    let mut previous = "";
    let mut remaining = expanded;
    for line in lines {
        let mut fields = line.splitn(3, ' ');
        let mode = match fields.next()? {
            "644" => 0o644,
            "755" => 0o755,
            _ => return None,
        };
        let len = number(fields.next()?, remaining)?;
        let path = fields.next()?;
        if path <= previous
            || path.len() > 240
            || !path.contains('/')
            || !matches!(
                path.split('/').next()?,
                "bin" | "lib" | "usr" | "etc" | "xl"
            )
            || path.split('/').any(|s| matches!(s, "" | "." | ".."))
            || !path
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"_./%+ -".contains(&c))
        {
            return None;
        }
        remaining -= len;
        previous = path;
        files.push((path, mode, len as u64));
    }
    (remaining == 0).then_some(Plan {
        bytes,
        expanded,
        digest,
        hashes,
        files,
    })
}

fn receive(port: &mut File, tag: &str, plan: &Plan, wire: &mut File) -> Result<(), u8> {
    raw(port).map_err(|_| 2)?;
    let start = Instant::now();
    let mut remaining = plan.bytes;
    let mut buf = [0u8; 32768];
    let mut fds = Poll {
        fd: port.as_raw_fd(),
        events: 1,
        returned: 0,
    };
    while remaining != 0 {
        if start.elapsed() >= Duration::from_secs(28) {
            return Err(4);
        }
        if remaining == plan.bytes {
            writeln!(port, "\nASTONC-PACK {tag} {} {}", plan.bytes, plan.digest).map_err(|_| 3)?;
        }
        let ready = unsafe { poll(&mut fds, 1, 400) };
        if ready < 0 || fds.returned & !1 != 0 {
            return Err(3);
        }
        if ready == 0 {
            continue;
        }
        let limit = remaining.min(buf.len());
        match port.read(&mut buf[..limit]) {
            Ok(0) => return Err(3),
            Ok(n) => {
                wire.write_all(&buf[..n]).map_err(|_| 5)?;
                remaining -= n;
            }
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => continue,
            Err(_) => return Err(3),
        }
    }
    Ok(())
}

/// Best effort display evidence. A stalled ACM reader must leave time for the
/// final records and the normal return to the bootloader.
pub fn send(port: &mut File, mut data: &[u8], deadline: Instant) -> bool {
    let mut fds = Poll {
        fd: port.as_raw_fd(),
        events: 4,
        returned: 0,
    };
    while !data.is_empty() && Instant::now() < deadline {
        match port.write(data) {
            Ok(0) => return false,
            Ok(n) => data = &data[n..],
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                if unsafe { poll(&mut fds, 1, 50) } < 0 || fds.returned & !4 != 0 {
                    return false;
                }
            }
            Err(_) => return false,
        }
    }
    // Spreading the bulk output over multiple USB frames keeps the host's
    // CDC receive queue from overrunning. No pacing runs during observation.
    if data.is_empty() {
        std::thread::sleep(Duration::from_micros(850));
        true
    } else {
        false
    }
}

fn unpack(wire: File, size: usize) -> Result<File, u8> {
    seal(&wire, true).map_err(|_| 5)?;
    let mut data = memory().map_err(|_| 5)?;
    data.set_len(size as u64).map_err(|_| 5)?;
    let status = Command::new("/bin/astonc-inflate")
        .env_clear()
        .gid(1000)
        .uid(1000)
        .stdin(wire)
        .stdout(data.try_clone().map_err(|_| 5)?)
        .stderr(Stdio::null())
        .status()
        .map_err(|_| 6)?;
    match status.code() {
        Some(0) => (),
        Some(n @ 1..=5) => return Err(10 + n as u8),
        _ => return Err(6),
    }
    seal(&data, true).map_err(|_| 5)?;
    data.rewind().map_err(|_| 5)?;
    Ok(data)
}

fn install(plan: &Plan, mut data: File) -> io::Result<()> {
    // Root directory of this initramfs only. No device or data partition
    // exists in the profile. No symlinks are created until all writes end.
    for &(key, mode, n) in &plan.files {
        let path = Path::new("/").join(key);
        fs::create_dir_all(path.parent().ok_or(io::ErrorKind::InvalidData)?)?;
        let mut output = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(mode)
            .open(path)?;
        if io::copy(&mut Read::by_ref(&mut data).take(n), &mut output)? != n {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
    }
    for dir in ["/usr/lib/fajita-gl", "/usr/lib/fajita-app-gl"] {
        symlink("libGLESv2.so", Path::new(dir).join("libEGL.so"))?;
    }
    symlink(
        "../qt4/plugins/imageformats",
        "/usr/lib/mcompositor/imageformats",
    )?;
    symlink("/usr/share/mlocale/icu", "/usr/share/meegotouch/icu")?;
    let quick = Path::new("/etc/xdg/meegotouchhome-nokia/applications");
    fs::create_dir_all(quick)?;
    for (i, app) in ["call-history", "messaging-ui", "camera-ui", "browser"]
        .iter()
        .enumerate()
    {
        symlink(
            format!("/usr/share/applications/{app}.desktop"),
            quick.join(format!("quicklaunchbar{i}.desktop")),
        )?;
    }
    Ok(())
}

pub fn load(port: &mut File, tag: &str) -> Result<(), u8> {
    let index = fs::read_to_string("/etc/astonc.list").map_err(|_| 1)?;
    let plan = plan(&index).ok_or(1)?;
    let mut wire = memory().map_err(|_| 5)?;
    wire.write_all(&plan.hashes).map_err(|_| 5)?;
    receive(port, tag, &plan, &mut wire)?;
    if wire.metadata().map_err(|_| 5)?.len() != (64 + plan.bytes) as u64 {
        return Err(5);
    }
    let data = unpack(wire, plan.expanded)?;
    install(&plan, data).map_err(|_| 7)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn locked_input_sizes_modes_and_destinations() {
        let header = format!("42 64 {} {}\n", "ab".repeat(32), "12".repeat(32));
        let text = format!("{header}644 0 etc/x\n755 64 usr/share/fonts/Nokia Pure/font.ttf\n");
        let good = plan(&text).unwrap();
        assert_eq!(good.files.len(), 2);
        assert_eq!(&good.hashes[..32], &[0xab; 32]);
        for bad in [
            "dev/x",
            "sys/test",
            "proc/self",
            "usr/../x",
            "/usr/x",
            "usr//x",
            "usr/a\r",
            "usr/a:1",
            "lib/a/.",
            "var/x",
            "usr/🔴",
        ] {
            assert!(plan(&text.replace("etc/x", bad)).is_none(), "{bad}");
        }
        for bad in [
            "644 1 etc/x",
            "6755 0 etc/x",
            "644 0 etc/x\n644 0 etc/x",
            "644 0 usr/z",
            "644 0 lib/a\n644 0 lib/a",
        ] {
            assert!(plan(&text.replace("644 0 etc/x", bad)).is_none(), "{bad}");
        }
        for bad in ["-9", "0", "50331649", "00042", "18446744073709551616"] {
            assert!(plan(&text.replacen("42", bad, 1)).is_none());
        }
        assert!(plan(text.trim_end()).is_none());
        assert!(plan(&text.replace("ab", "AF")).is_none());
        assert!(plan(&text.replace("1212", "1z12")).is_none());
    }
}

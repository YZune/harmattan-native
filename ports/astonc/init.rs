// SPDX-License-Identifier: GPL-2.0-only
//! Bounded RAM boot. No shell or command channel. Only the desktop profile
//! can receive the single byte sequence pinned in the boot archive.
#[cfg(aa551)]
mod aa551;
#[cfg(adreno)]
mod adreno;
#[cfg(all(desktop, not(replay)))]
mod direct;
#[cfg(all(desktop, replay))]
#[path = "tests/edge.rs"]
mod direct;
#[cfg(xorg)]
pub mod gui;
#[cfg(movie)]
mod live;
#[cfg(desktop)]
mod pages;
#[cfg(pr13)]
mod pr13;
#[cfg(desktop)]
mod scene;
#[cfg(desktop)]
mod session;
#[cfg(desktop)]
mod supplement;
#[cfg(live)]
pub mod xroot;

use std::ffi::{CStr, CString, c_char, c_int, c_void};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::FromRawFd;
use std::os::unix::fs::{OpenOptionsExt, symlink};
use std::path::Path;
use std::ptr;
use std::thread::sleep;
use std::time::{Duration, Instant};

const TAG: &str = env!("ASTONC_TAG");
const SERIAL: &str = env!("ASTONC_USB");
const PRODUCT: &str = env!("ASTONC_PRODUCT");
const GADGET: &str = "/config/usb_gadget/astonc";
const TIMEOUT: Duration = Duration::from_secs(75);
const PERIOD: Duration = Duration::from_millis(350);

unsafe extern "C" {
    fn mount(
        source: *const c_char,
        target: *const c_char,
        kind: *const c_char,
        flags: usize,
        data: *const c_void,
    ) -> c_int;
    #[cfg(not(return_fastboot))]
    fn reboot(command: c_int) -> c_int;
    #[cfg(return_fastboot)]
    fn syscall(number: i64, ...) -> i64;
    fn getpagesize() -> c_int;
    fn uname(buffer: *mut u8) -> c_int;
    fn shmget(key: c_int, len: usize, flags: c_int) -> c_int;
    fn shmctl(id: c_int, op: c_int, info: *mut c_void) -> c_int;
    fn pipe(fds: *mut c_int) -> c_int;
    fn fork() -> c_int;
    fn close(fd: c_int) -> c_int;
    fn setgroups(count: usize, groups: *const u32) -> c_int;
    fn setgid(group: u32) -> c_int;
    fn setuid(user: u32) -> c_int;
    fn alarm(seconds: u32) -> u32;
    fn dup2(a: c_int, b: c_int) -> c_int;
    fn execve(path: *const c_char, args: *const *const c_char, env: *const *const c_char) -> c_int;
    fn waitpid(pid: c_int, status: *mut c_int, flags: c_int) -> c_int;
    fn _exit(rc: c_int) -> !;
}

fn attach(kind: &CStr, target: &CStr) -> io::Result<()> {
    if unsafe {
        mount(
            kind.as_ptr(),
            target.as_ptr(),
            kind.as_ptr(),
            0,
            ptr::null(),
        )
    } != 0
    {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

// The headless kernel deliberately has no socketpair syscall. Spawn using
// the same one-way pipe for the assembly probe and the original ARM32 ELFs.
fn execute(path: &str, args: &[&str]) -> Result<String, i32> {
    let strings = std::iter::once(path)
        .chain(args.iter().copied())
        .map(CString::new)
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| 1027)?;
    let args = strings
        .iter()
        .map(|s| s.as_ptr())
        .chain(std::iter::once(ptr::null()))
        .collect::<Vec<_>>();
    let env = [c"LC_ALL=C".as_ptr(), c"HOME=/tmp".as_ptr(), ptr::null()];
    let mut fds = [0; 2];
    let errno = || 512 + io::Error::last_os_error().raw_os_error().unwrap_or(0);
    if unsafe { pipe(fds.as_mut_ptr()) } != 0 {
        return Err(errno());
    }
    let reader = unsafe { File::from_raw_fd(fds[0]) };
    let writer = unsafe { File::from_raw_fd(fds[1]) };
    let pid = unsafe { fork() };
    if pid == 0 {
        // Single-threaded PID 1. No allocation or Rust cleanup in the child.
        unsafe {
            close(fds[0]);
            if dup2(fds[1], 1) != 1 {
                _exit(125);
            }
            if fds[1] != 1 {
                close(fds[1]);
            }
            if setgroups(0, ptr::null()) != 0 || setgid(1000) != 0 || setuid(1000) != 0 {
                _exit(126);
            }
            alarm(9);
            execve(args[0], args.as_ptr(), env.as_ptr());
            _exit(127);
        }
    }
    if pid < 0 {
        return Err(errno());
    }
    drop(writer);
    let mut bytes = Vec::new();
    let read = reader.take(8193).read_to_end(&mut bytes);
    let mut status = 0;
    if unsafe { waitpid(pid, &mut status, 0) } != pid {
        return Err(errno());
    }
    if status & 127 != 0 {
        return Err(256 + (status & 127));
    }
    if status != 0 {
        return Err((status >> 8) & 255);
    }
    if read.is_err() || bytes.len() > 8192 {
        return Err(1025);
    }
    String::from_utf8(bytes).map_err(|_| 1026)
}

fn native() -> bool {
    execute("/arm64", &["armv7"]).as_deref()
        == Ok("HARMATTAN_ARM64_EXEC_OK\nHARMATTAN_ARM32_EXEC_OK\n")
}

fn shared_memory() -> bool {
    // IPC_PRIVATE, IPC_CREAT, mode 0600. Remove the test segment immediately.
    let id = unsafe { shmget(0, 4096, 0o1600) };
    id >= 0 && unsafe { shmctl(id, 0, ptr::null_mut()) } == 0
}

fn release() -> String {
    let mut uts = [0u8; 65 * 6];
    if unsafe { uname(uts.as_mut_ptr()) } != 0 {
        return "unknown".into();
    }
    let r = &uts[130..195];
    String::from_utf8_lossy(r.split(|b| *b == 0).next().unwrap_or_default()).into_owned()
}

fn value(path: &str) -> String {
    let s = fs::read_to_string(path).unwrap_or_default();
    let s = s.trim();
    if s.is_empty()
        || s.len() > 30
        || !s
            .bytes()
            .all(|b| b.is_ascii_digit() || b == b',' || b == b'-')
    {
        return "unknown".into();
    }
    s.to_owned()
}

fn hex(data: &[u8]) -> String {
    use std::fmt::Write as _;
    let mut text = String::with_capacity(data.len() * 2);
    for b in data {
        let _ = write!(text, "{b:02x}");
    }
    text
}

fn report(
    #[cfg(aa551)] frame: &mut Option<aa551::Scanout>,
    #[cfg(aa551)] connected: bool,
    #[cfg(xorg)] session: &mut Option<gui::Session>,
    #[cfg(any(touch, live))] port: &mut Option<File>,
) -> (String, String) {
    let os = release();
    let pages = unsafe { getpagesize() };
    let cpus = value("/sys/devices/system/cpu/online");
    let mask = value("/sys/devices/system/cpu/aarch32_el0");
    let elf = native() as u8;
    let ipc = shared_memory() as u8;
    let get = |key: &str| {
        fs::read(format!(
            "/sys/firmware/devicetree/base/chosen/astonc,live-{key}"
        ))
        .unwrap_or_default()
    };
    let info = get("info");
    let memory = get("memory");
    let header = get("header");
    let reg = get("reg");
    let flags = get("flags");
    let pass = os == "7.3.9-astonc-ram"
        && pages == 4096
        && cpus == "0-7"
        && mask == "0-2,5-6"
        && elf == 1
        && ipc == 1
        && matches!(
            info.as_slice(),
            [2, 34..=96, _, 0..=32, 0..=2, 0..=2, 0..=1, 0..=1]
        )
        && info[2] <= info[1]
        && flags.iter().all(|f| *f < 2)
        && !memory.is_empty()
        && memory.len().is_multiple_of(16)
        && header.len() == 16 * info[3] as usize
        && flags.len() == info[1] as usize
        && reg.len() == 16 * flags.len();
    #[cfg(pr13)]
    let (extra, pass) = {
        let qt = pr13::ResultSet::run();
        (qt.summary(), pass && qt.ok())
    };
    #[cfg(all(pr13, not(aa551)))]
    let version = "ASTONC3";
    #[cfg(aa551)]
    let (version, extra, pass) = {
        let ready = pass && info == [2, 43, 19, 0, 1, 1, 1, 1];
        #[cfg(desktop)]
        let started = Instant::now();
        #[cfg(desktop)]
        let transfer = match (ready && connected, port.as_mut()) {
            (true, Some(serial)) => supplement::load(serial, TAG),
            _ => Ok(()),
        };
        #[cfg(desktop)]
        let ready = ready && transfer.is_ok();
        #[cfg(not(xorg))]
        let (version, display, owner) = {
            let (r, owner) = aa551::start(ready, connected, aa551::paint);
            ("ASTONC5", r, owner)
        };
        #[cfg(xorg)]
        let (version, display, owner, stage) = {
            let stage = if ready && connected {
                match gui::Session::launch() {
                    Ok(running) => {
                        *session = Some(running);
                        10
                    }
                    Err(step) => step,
                }
            } else {
                0
            };
            let (r, owner) = aa551::start(stage == 10, connected, |pixels, stride| {
                if let Some(session) = session {
                    session.paint(pixels, stride);
                }
            });
            let protocol = if cfg!(adreno) {
                if cfg!(replay) {
                    "ASTONC15"
                } else if cfg!(swipe) {
                    "ASTONC14"
                } else {
                    "ASTONC13"
                }
            } else if cfg!(replay) {
                "ASTONC12"
            } else if cfg!(swipe) {
                "ASTONC11"
            } else if cfg!(desktop) {
                "ASTONC10"
            } else if cfg!(movie) {
                "ASTONC9"
            } else if cfg!(touch) {
                "ASTONC8"
            } else {
                "ASTONC6"
            };
            (protocol, r, owner, stage)
        };
        *frame = owner;
        let extra = extra + &display.summary();
        #[cfg(xorg)]
        let extra = extra + &gui::summary(stage);
        let pass = pass && display.ok();
        #[cfg(movie)]
        let (extra, pass) = {
            let motion = match (pass, session.as_mut(), frame.as_mut(), port.as_mut()) {
                (true, Some(running), Some(visible), Some(serial)) => {
                    live::Motion::run(running, visible, |code| {
                        let _ = writeln!(serial, "\nASTONC-PROBE {TAG} {code}");
                    })
                }
                _ => live::Motion::default(),
            };
            if !motion.ok() {
                *frame = None;
            }
            (extra + &motion.summary(), pass && motion.ok())
        };
        #[cfg(desktop)]
        let (extra, pass) = {
            let result = match (pass, session.take(), frame.as_mut(), port.as_mut()) {
                (true, Some(qt), Some(screen), Some(serial)) => {
                    let mut result = scene::ResultSet::run(qt, screen, started, |code| {
                        let _ = writeln!(serial, "\nASTONC-PROBE {TAG} {code}");
                    });
                    if let Some(rgb) = result.picture.as_ref() {
                        let deadline = (started + Duration::from_secs(64))
                            .min(Instant::now() + Duration::from_secs(5));
                        for (y, row) in rgb.chunks_exact(480 * 3).enumerate() {
                            let line = format!("\nASTONC-RGB {TAG} {y} {}\n", hex(row));
                            if !supplement::send(serial, line.as_bytes(), deadline) {
                                result.incomplete();
                                break;
                            }
                        }
                    }
                    #[cfg(replay)]
                    if result.ok() {
                        let deadline = (started + Duration::from_secs(64))
                            .min(Instant::now() + Duration::from_secs(28));
                        if !result.capture.send(TAG, |head, data| {
                            let line = format!("\n{head}{}\n", hex(data));
                            supplement::send(serial, line.as_bytes(), deadline)
                        }) {
                            result.incomplete();
                        }
                    }
                    result
                }
                _ => transfer
                    .err()
                    .map(scene::ResultSet::transfer)
                    .unwrap_or_default(),
            };
            if !result.ok() {
                *frame = None;
            }
            (extra + &result.summary(), pass && result.ok())
        };
        #[cfg(all(touch, not(desktop)))]
        let (extra, pass) = {
            let input = match (pass, session.as_mut(), port.as_mut()) {
                (true, Some(running), Some(serial)) => gui::input::observe(running, |code| {
                    let _ = writeln!(serial, "\nASTONC-PROBE {TAG} {code}");
                }),
                _ => gui::routing::Evidence::default(),
            };
            (extra + &input.summary(), pass && input.stage == 10)
        };
        (version, extra, pass)
    };
    #[cfg(not(pr13))]
    let (version, extra) = ("ASTONC2", "");
    (
        format!(
            "\n{version} {TAG} {os} {pages} {cpus} {mask} {elf} {ipc} {} {} {} {} {}{extra} END\n",
            hex(&info),
            hex(&flags),
            hex(&reg),
            hex(&memory),
            if header.is_empty() {
                "-".to_string()
            } else {
                hex(&header)
            }
        ),
        format!("{}{extra}", summary(pass, &info)),
    )
}

// Status changes with the boot. Send it only over ACM so the Mac sees a
// stable USB device, independent of the image and this run's measurements.
fn summary(pass: bool, info: &[u8]) -> String {
    let status = if pass { "OK" } else { "CHECK" };
    let mut name = format!("Ace3 RAM 7.3.9 {status}");
    if let &[2, fixed, added, headers, argument, default, link, mode] = info {
        let panel = |v| match v {
            1 => "AA551",
            2 => "VTDR6130",
            _ => "unknown",
        };
        name.push_str(&format!(
            " F{fixed} N{added} H{headers} DSI-{} Iris-{} Link{link} Mode{mode}",
            panel(argument),
            panel(default)
        ));
    }
    name
}

fn put(path: &str, data: &str) -> io::Result<()> {
    OpenOptions::new()
        .write(true)
        .open(Path::new(GADGET).join(path))?
        .write_all(data.as_bytes())
}

fn gadget() -> io::Result<()> {
    // The unmodified ARM64 probe execs ./armv7 from the initramfs root.
    // Keep PID 1 there even when starting ACM before the probes.
    let root = Path::new(GADGET);
    fs::create_dir(root)?;
    for (name, val) in [
        ("idVendor", "0x1d6b"),
        ("idProduct", "0x0104"),
        ("bDeviceClass", "0xef"),
        ("bDeviceSubClass", "0x02"),
        ("bDeviceProtocol", "0x01"),
    ] {
        put(name, val)?;
    }
    fs::create_dir(root.join("strings/0x409"))?;
    put("strings/0x409/serialnumber", SERIAL)?;
    put("strings/0x409/manufacturer", "Linux")?;
    put("strings/0x409/product", PRODUCT)?;
    fs::create_dir(root.join("configs/c.1"))?;
    fs::create_dir(root.join("configs/c.1/strings/0x409"))?;
    put(
        "configs/c.1/strings/0x409/configuration",
        "Read-only diagnostics",
    )?;
    fs::create_dir(root.join("functions/acm.usb0"))?;
    symlink(
        root.join("functions/acm.usb0"),
        root.join("configs/c.1/acm.usb0"),
    )
}

fn bind() -> Option<std::path::PathBuf> {
    let mut list = fs::read_dir("/sys/class/udc").ok()?;
    let node = list.next()?.ok()?;
    if list.next().is_some() {
        return None;
    }
    put("UDC", &node.file_name().to_string_lossy()).ok()?;
    Some(node.path().join("state"))
}

fn open_serial() -> Option<File> {
    // O_NONBLOCK | O_NOCTTY. All other profiles are output only.
    OpenOptions::new()
        .read(cfg!(desktop))
        .write(true)
        .custom_flags(0x800 | 0x100)
        .open("/dev/ttyGS0")
        .ok()
}

fn run(start: Instant) -> io::Result<()> {
    attach(c"devtmpfs", c"/dev")?;
    attach(c"sysfs", c"/sys")?;
    attach(c"configfs", c"/config")?;
    #[cfg(pr13)]
    attach(c"proc", c"/proc")?;
    gadget()?;
    let mut state = bind();
    let mut port = None;
    #[cfg(aa551)]
    while start.elapsed() < Duration::from_secs(6) {
        if state.is_none() {
            state = bind();
        }
        if state
            .as_ref()
            .and_then(|p| fs::read_to_string(p).ok())
            .is_some_and(|s| s.trim() == "configured")
        {
            port = open_serial();
            if port.is_some() {
                sleep(Duration::from_millis(350));
                break;
            }
        }
        sleep(Duration::from_millis(50));
    }
    #[cfg(aa551)]
    let mut frame = None;
    #[cfg(xorg)]
    let mut session = None;
    #[cfg(xorg)]
    let (record, name) = report(
        &mut frame,
        port.is_some(),
        &mut session,
        #[cfg(any(touch, live))]
        &mut port,
    );
    #[cfg(all(aa551, not(xorg)))]
    let (record, name) = report(&mut frame, port.is_some());
    #[cfg(not(aa551))]
    let (record, name) = report();
    let record = format!("\nASTONC-STATUS {TAG} {name}{record}");
    while start.elapsed() < TIMEOUT {
        #[cfg(aa551)]
        if frame.as_ref().is_some_and(aa551::Scanout::expired) {
            frame = None;
        }
        #[cfg(xorg)]
        if session
            .as_mut()
            .is_some_and(|s| frame.is_none() || !s.alive())
        {
            frame = None;
            session = None;
        }
        if state.is_none() {
            state = bind();
        }
        // A USB connection can disappear during enumeration. Wait for a
        // configured host before queuing any complete records.
        let ready = state
            .as_ref()
            .and_then(|path| fs::read_to_string(path).ok())
            .is_some_and(|s| s.trim() == "configured");
        if !ready {
            port = None;
        } else if port.is_none() {
            port = open_serial();
        }
        if let Some(f) = port.as_mut() {
            if f.write_all(record.as_bytes()).is_err() {
                port = None;
            }
        }
        sleep(PERIOD);
    }
    drop(port);
    if state.is_some() && put("UDC", "\n").is_ok() {
        // Give the host time to release the ACM interface before the warm reset.
        sleep(Duration::from_secs(1));
    }
    Ok(())
}

fn main() {
    if std::process::id() != 1 {
        #[cfg(xorg)]
        gui::xkb();
        #[cfg(not(xorg))]
        std::process::exit(2);
    }
    let start = Instant::now();
    if run(start).is_err() {
        sleep(Duration::from_secs(3));
    }
    // AArch64 __NR_reboot and Linux UAPI RESTART2. The standard reboot
    // notifier translates this single command to the PMK8550 reason cell.
    #[cfg(return_fastboot)]
    unsafe {
        const SYS_REBOOT: i64 = 142;
        const MAGIC1: u64 = 0xfee1dead;
        const MAGIC2: u64 = 672274793;
        const RESTART2: u64 = 0xa1b2c3d4;
        syscall(SYS_REBOOT, MAGIC1, MAGIC2, RESTART2, c"bootloader".as_ptr());
    }
    #[cfg(not(return_fastboot))]
    unsafe {
        reboot(0x01234567);
    }
    // Keep PID 1 alive for the independent kernel deadline if reboot failed.
    loop {
        sleep(Duration::from_secs(1));
    }
}

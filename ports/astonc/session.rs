// SPDX-License-Identifier: GPL-2.0-only
//! Minimal volatile service chain for the original Harmattan Home and WM.
use crate::{
    gui::{Process, exec_maps},
    supplement, xroot,
};
use std::fs::{self, File, Permissions};
use std::io::{self, Read};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::{
    fs::{FileTypeExt, MetadataExt, PermissionsExt, chown},
    process::CommandExt,
};
use std::process::{Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const WM: &str = "/usr/bin/mcompositor";
const HOME: &str = "/usr/bin/meegotouchhome";
const CALC: &str = "/usr/bin/calc";
const THEME: &str = "/usr/bin/mthemedaemon";
#[cfg(adreno)]
const PROBE: &str = "GLES renderer=FD740 size=854x480 pixel=ok\n";
#[cfg(not(adreno))]
const PROBE: &str = "GLES renderer=softpipe size=854x480 pixel=ok\n";
const WORKER: &str = "/bin/gles-worker";
const BUS: &str = "/bin/dbus-daemon";
const GCONF: &str = "/usr/lib/gconf2/gconfd-2";
const CLIENT: &str = "/usr/lib/fajita-gl/libGLESv2.so";
const RASTER: &str = "/usr/lib/libfajita-raster.so";
const GL: &str = "/usr/lib/fajita-app-gl/libGLESv2.so";
const SYSTEM: &str = "/var/run/dbus/system_bus_socket";
const USER_BUS: &str = "/tmp/bus";

unsafe extern "C" {
    fn socketpair(family: i32, kind: i32, protocol: i32, ends: *mut i32) -> i32;
    fn fcntl(fd: i32, op: i32, value: i32) -> i32;
    #[cfg(aa551)]
    fn sched_setaffinity(pid: i32, bytes: usize, mask: *const u64) -> i32;
}

// SM8550 CPU7 is the Cortex-X3. Only the AArch64 worker process
// can use it here. Keep the original 32-bit service affinities intact.
#[cfg(aa551)]
const RENDER_CPU: u32 = 7;

fn pair() -> io::Result<[OwnedFd; 2]> {
    let mut fds = [-1; 2];
    // AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC.
    if unsafe { socketpair(1, 5 | 0x80000, 0, fds.as_mut_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(fds.map(|fd| unsafe { OwnedFd::from_raw_fd(fd) }))
}

fn dirs() -> io::Result<()> {
    for dir in [
        "/dev/shm",
        "/var/run/dbus",
        "/var/tmp",
        "/var/cache/meegotouch",
        "/var/cache/meegotouch/css",
        "/var/cache/meegotouch/themedaemon",
        "/var/cache/meegotouch/themedaemon/images",
        "/home/user",
        "/home/user/.gconf",
        "/home/user/.config",
        "/home/user/.cache",
        "/home/user/.local",
        "/home/user/.local/share",
        "/home/user/.local/share/applications",
    ] {
        fs::create_dir_all(dir)?;
        chown(dir, Some(1000), Some(1000))?;
    }
    let base = "/etc/osso-af-init/gconf-dir";
    for suffix in [
        "",
        "/meegotouch",
        "/meegotouch/theme",
        "/meegotouch/%gconf.xml",
        "/meegotouch/theme/%gconf.xml",
    ] {
        chown(format!("{base}{suffix}"), Some(1000), Some(1000))?;
    }
    fs::set_permissions(base, Permissions::from_mode(0o700))?;
    Ok(())
}

fn command(path: &str, session: bool) -> Command {
    let mut c = Command::new(path);
    c.env_clear()
        .env("HOME", "/home/user")
        .env("USER", "user")
        .env("PATH", "/usr/bin:/bin")
        .env("DISPLAY", ":0")
        .env("LANG", "zh_CN")
        .env("LC_ALL", "zh_CN")
        .env("XDG_DATA_DIRS", "/usr/share")
        .env("XDG_CONFIG_HOME", "/home/user/.config")
        .env("XDG_CACHE_HOME", "/home/user/.cache")
        .env("XDG_DATA_HOME", "/home/user/.local/share")
        .env("QT_GRAPHICSSYSTEM", "raster")
        .env("QT_PLUGIN_PATH", "/usr/lib/qt4/plugins")
        .env("M_OUTPUT_LEVEL", "warning")
        .env("DBUS_SYSTEM_BUS_ADDRESS", format!("unix:path={SYSTEM}"))
        .gid(1000)
        .uid(1000)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if session {
        c.env("DBUS_SESSION_BUS_ADDRESS", format!("unix:path={USER_BUS}"));
    }
    c
}

fn endpoint(p: &mut Process, path: &str) -> bool {
    let start = Instant::now();
    while p.alive() && start.elapsed() < Duration::from_secs(4) {
        if fs::symlink_metadata(path).is_ok_and(|m| m.uid() == 1000 && m.file_type().is_socket()) {
            return true;
        }
        sleep(Duration::from_millis(20));
    }
    false
}

fn settings(args: &[&str], expected: &[u8]) -> bool {
    let Ok(child) = command("/usr/bin/gconftool-2", false)
        .args(args)
        .stdout(Stdio::piped())
        .spawn()
    else {
        return false;
    };
    let mut p = Process(child);
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(4) {
        match p.0.try_wait() {
            Ok(None) => sleep(Duration::from_millis(15)),
            Ok(Some(code)) if code.success() => {
                let mut buf = Vec::new();
                return p
                    .0
                    .stdout
                    .take()
                    .is_some_and(|s| s.take(128).read_to_end(&mut buf).is_ok())
                    && buf == expected;
            }
            _ => return false,
        }
    }
    false
}

fn theme() -> io::Result<Process> {
    // mthemedaemon binds one original, user-owned socket in /var/run.
    let dir = "/var/run";
    chown(dir, Some(0), Some(1000))?;
    fs::set_permissions(dir, Permissions::from_mode(0o1770))?;
    let child = command(THEME, true)
        .env("LD_LIBRARY_PATH", "/usr/lib/fajita-app-gl")
        .spawn();
    let mut child = child.map(Process);
    let ok = child
        .as_mut()
        .is_ok_and(|p| endpoint(p, "/var/run/m.mthemedaemon"));
    fs::set_permissions(dir, Permissions::from_mode(0o755))?;
    chown(dir, Some(0), Some(0))?;
    if !ok {
        return Err(io::ErrorKind::TimedOut.into());
    }
    child
}

fn graphics(
    path: &str,
    channel: OwnedFd,
    mem: &File,
    log: &File,
    render: Option<File>,
) -> io::Result<Process> {
    let fd = mem.as_raw_fd();
    if fd < 3 {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    let mut c = command(path, true);
    c.stdin(channel)
        .stderr(log.try_clone()?)
        .env("FAJITA_GLES_RAM", fd.to_string());
    if render.is_some() != (path == WORKER && cfg!(adreno)) {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    if path == WORKER {
        #[cfg(adreno)]
        {
            let node = render
                .as_ref()
                .ok_or(io::ErrorKind::InvalidInput)?
                .as_raw_fd();
            if node < 3 {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            c.env("GBM_BACKENDS_PATH", "/xl/lib")
                .env("GBM_BACKEND", "dri")
                .env("MESA_SHADER_CACHE_DISABLE", "true")
                .env("FAJITA_RENDER_FD", node.to_string());
            // Clear CLOEXEC only in the worker child. The parent drops
            // the File after spawn, before the original manager starts.
            unsafe {
                c.pre_exec(move || {
                    if fcntl(node, 2, 0) == 0 {
                        Ok(())
                    } else {
                        Err(io::Error::last_os_error())
                    }
                });
            }
        }
        #[cfg(not(adreno))]
        c.env("LIBGL_ALWAYS_SOFTWARE", "1")
            .env("GALLIUM_DRIVER", "softpipe")
            .env("EGL_PLATFORM", "surfaceless")
            .env("MESA_SHADER_CACHE_DISABLE", "true");
        #[cfg(aa551)]
        unsafe {
            c.pre_exec(|| {
                let mask = 1u64 << RENDER_CPU;
                if sched_setaffinity(0, size_of_val(&mask), &mask) != 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
    } else {
        c.env("LD_LIBRARY_PATH", "/usr/lib/fajita-gl")
            .env("LD_PRELOAD", CLIENT)
            .arg("-nohung");
    }
    // Only the two private endpoints inherit the fixed-size channel memfd.
    unsafe {
        c.pre_exec(move || {
            if fcntl(fd, 2, 0) == 0 {
                Ok(())
            } else {
                Err(io::Error::last_os_error())
            }
        });
    }
    c.spawn().map(Process)
}

fn logged(log: &mut File) -> Option<String> {
    // Read with pread so the child's independent append position is intact.
    use std::os::unix::fs::FileExt;
    let size = usize::try_from(log.metadata().ok()?.len()).ok()?;
    if size > 256 * 1024 {
        return None;
    }
    let mut buf = vec![0; size];
    log.read_exact_at(&mut buf, 0).ok()?;
    String::from_utf8(buf).ok()
}

fn app(path: &str) -> io::Result<Process> {
    let mut c = command(path, true);
    c.env("LD_LIBRARY_PATH", "/usr/lib/fajita-app-gl");
    if path == HOME {
        c.env(
            "LD_PRELOAD",
            format!("/usr/lib/libfajita-paint.so {RASTER} {GL}"),
        );
    } else {
        c.env("LD_PRELOAD", format!("{RASTER} {GL}"));
    }
    c.args([
        "-graphicssystem",
        "raster",
        "-target",
        "Default",
        "-fullscreen",
    ])
    .spawn()
    .map(Process)
}

fn owns(p: &Process, paths: &[&str]) -> bool {
    p.maps().is_some_and(|m| exec_maps(&m, paths))
}

pub(crate) struct Desktop {
    calc: Option<Process>,
    home: Process,
    manager: Process,
    worker: Process,
    theme: Process,
    bus: Process,
    settings: Process,
    system: Process,
    server: Process,
    wm_log: File,
    gl_log: File,
    owner: u32,
}

impl Desktop {
    pub fn launch(server: Process, reader: &mut xroot::Reader) -> Result<Self, u8> {
        dirs().map_err(|_| 1)?;
        let mut system = command(BUS, false)
            .args(["--system", "--nofork"])
            .spawn()
            .map(Process)
            .map_err(|_| 2)?;
        if !endpoint(&mut system, SYSTEM) {
            return Err(2);
        }
        let mut gconf = command(GCONF, false).spawn().map(Process).map_err(|_| 3)?;
        sleep(Duration::from_millis(450));
        if !gconf.alive() || !settings(&["-g", "/meegotouch/theme/name"], b"blanco\n") {
            return Err(3);
        }
        if !settings(
            &[
                "-t",
                "string",
                "-s",
                "/meegotouch/i18n/language",
                "zh",
                "/meegotouch/i18n/lc_time",
                "zh_CN",
                "/meegotouch/i18n/region",
                "zh_CN",
            ],
            b"",
        ) || !settings(&["-g", "/meegotouch/i18n/language"], b"zh\n")
        {
            return Err(4);
        }
        let mut bus = command(BUS, true)
            .args(["--session", "--nofork"])
            .spawn()
            .map(Process)
            .map_err(|_| 5)?;
        if !endpoint(&mut bus, USER_BUS) {
            return Err(5);
        }
        let theme = theme().map_err(|_| 6)?;
        let [client, renderer] = pair().map_err(|_| 7)?;
        let mem = supplement::memory().map_err(|_| 7)?;
        // Same layout as struct gl_channel. The worker checks it again.
        mem.set_len((8 * 1024 * 1024 + xroot::BYTES + 24) as u64)
            .map_err(|_| 7)?;
        supplement::seal(&mem, false).map_err(|_| 7)?;
        let mut gl_log = supplement::memory().map_err(|_| 7)?;
        let wm_log = supplement::memory().map_err(|_| 7)?;
        reader.listen().map_err(|_| 8)?;
        #[cfg(adreno)]
        let node = Some(crate::adreno::open()?);
        #[cfg(not(adreno))]
        let node = None;
        let mut worker = graphics(WORKER, renderer, &mem, &gl_log, node).map_err(|_| 9)?;
        let start = Instant::now();
        loop {
            if !worker.alive() || start.elapsed() >= Duration::from_secs(5) {
                #[cfg(adreno)]
                if let Ok(Some(status)) = worker.0.try_wait() {
                    return Err(100 + status.code().unwrap_or(99).min(99) as u8);
                }
                return Err(9);
            }
            if logged(&mut gl_log).is_some_and(|s| s.contains(PROBE)) {
                break;
            }
            sleep(Duration::from_millis(20));
        }
        let mut manager = graphics(WM, client, &mem, &wm_log, None).map_err(|_| 10)?;
        drop(mem);
        let start = Instant::now();
        let owner = loop {
            if !manager.alive() || !worker.alive() || start.elapsed() >= Duration::from_secs(7) {
                return Err(10);
            }
            let id = reader.manager().map_err(|_| 11)?;
            if id != 0
                && reader.swaps.latest.number >= 1
                && owns(
                    &manager,
                    &["/usr/lib/mcompositor/libnokiaswipeextension.so"],
                )
            {
                break id;
            }
            sleep(Duration::from_millis(20));
        };
        let home = app(HOME).map_err(|_| 12)?;
        Ok(Self {
            server,
            system,
            settings: gconf,
            bus,
            theme,
            manager,
            worker,
            home,
            calc: None,
            wm_log,
            gl_log,
            owner,
        })
    }

    pub fn calculator(&mut self) -> Result<(), u8> {
        if self.calc.is_some() {
            return Err(13);
        }
        self.calc = Some(app(CALC).map_err(|_| 13)?);
        Ok(())
    }

    pub fn pids(&self) -> [u32; 8] {
        [
            self.manager.0.id(),
            self.worker.0.id(),
            self.home.0.id(),
            self.calc.as_ref().map_or(0, |p| p.0.id()),
            self.theme.0.id(),
            self.system.0.id(),
            self.bus.0.id(),
            self.settings.0.id(),
        ]
    }
    pub fn alive(&mut self) -> bool {
        self.server.alive()
            && self.home.alive()
            && self.manager.alive()
            && self.worker.alive()
            && self.system.alive()
            && self.bus.alive()
            && self.settings.alive()
            && self.theme.alive()
            && self.calc.as_mut().is_none_or(Process::alive)
    }
    pub fn verify(&mut self, reader: &mut xroot::Reader) -> Result<(), u8> {
        #[cfg(aa551)]
        {
            let key = format!("Cpus_allowed_list:\t{RENDER_CPU}");
            if !fs::read_to_string(format!("/proc/{}/status", self.worker.0.id()))
                .is_ok_and(|status| status.lines().any(|line| line == key))
            {
                return Err(32);
            }
        }
        let checks = [
            owns(
                &self.server,
                &["/usr/bin/Xorg", "/usr/lib/xorg/modules/input/mtev.so"],
            ),
            owns(
                &self.manager,
                &[
                    WM,
                    "/lib/libmcompositor.so.1",
                    "/lib/libQtOpenGL.so.4",
                    CLIENT,
                    "/usr/lib/mcompositor/libnokiaswipeextension.so",
                ],
            ),
            owns(
                &self.worker,
                &[
                    WORKER,
                    "/xl/lib/libEGL.so.1",
                    "/xl/lib/libGLESv2.so.2",
                    "/xl/lib/libgallium-25.2.7.so",
                    #[cfg(adreno)]
                    "/xl/lib/libgbm.so.1",
                    #[cfg(adreno)]
                    "/xl/lib/dri_gbm.so",
                ],
            ),
            owns(&self.theme, &[THEME]) && owns(&self.settings, &[GCONF, "/lib/libgconf-2.so.4"]),
            owns(&self.bus, &[BUS]) && owns(&self.system, &[BUS]),
            owns(
                &self.home,
                &[
                    HOME,
                    "/lib/libmeegotouchhome.so.1",
                    "/lib/libmeegotouchcore.so.0",
                    "/lib/libQtGui.so.4",
                    RASTER,
                    GL,
                ],
            ),
            self.calc
                .as_ref()
                .is_none_or(|p| owns(p, &[CALC, "/lib/libQtGui.so.4", RASTER, GL])),
            reader.manager().ok() == Some(self.owner),
        ];
        if let Some(i) = checks.iter().position(|x| !*x) {
            return Err(i as u8 + 20);
        }
        let gl = logged(&mut self.gl_log).ok_or(28)?;
        let wm = logged(&mut self.wm_log).ok_or(29)?;
        if !gl.contains("GLES texture_image=1\n")
            || !gl.contains("GLES linear=1 bgra=1\n")
            || gl.lines().any(|line| {
                line.starts_with("GLES ")
                    && (line.contains("failed=")
                        || line.contains("error=")
                        || line.contains("rejected=")
                        || line.contains("fault="))
            })
            || !gl.lines().any(valid_draw)
        {
            return Err(28);
        }
        if !wm.contains("EGL shared_swap=1\n")
            || !wm.contains("EGL live_pixmap=1\n")
            || [
                "Couldn't find touchscreen",
                "EGL invalid",
                "EGL disconnected",
                "WM loader-error=",
            ]
            .iter()
            .any(|s| wm.contains(s))
        {
            return Err(29);
        }
        Ok(())
    }
}

fn valid_draw(line: &str) -> bool {
    let mut parts = line.split_ascii_whitespace();
    parts.next() == Some("GLES")
        && ["swaps=", "draws=", "uploads=", "programs="]
            .iter()
            .all(|k| {
                parts
                    .next()
                    .and_then(|s| s.strip_prefix(k)?.parse::<u32>().ok())
                    .is_some_and(|v| v > 0)
            })
        && parts.next() == Some("errors=0")
        && parts.next().is_none()
}

#[test]
fn require_actual_draws_and_unbroken_reply() {
    let valid = "GLES swaps=10 draws=18 uploads=8 programs=6 errors=0";
    assert!(valid_draw(valid));
    for s in [
        valid.replace("errors=0", "errors=1"),
        valid.replace("draws=18", "draws=0"),
        valid.replace("swaps=10", "swaps="),
        format!("{valid} trailing"),
    ] {
        assert!(!valid_draw(&s));
    }
}

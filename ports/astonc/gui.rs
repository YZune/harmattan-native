// SPDX-License-Identifier: GPL-2.0-only
//! Inspect the original server and Qt window before requesting a modeset.
use std::fs::{self, File};
use std::io::Read;
use std::os::unix::fs::FileTypeExt;
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const XKB: &str = concat!(
    "\"/usr/bin/xkbcomp\" -w 1 \"-R/usr/share/X11/xkb\" -xkm \"-\" ",
    "-em1 \"The XKEYBOARD keymap compiler (xkbcomp) reports:\" -emp \"> \" ",
    "-eml \"Errors from xkbcomp are not fatal to the X server\" \"/tmp/server-0.xkm\""
);
const XORG: &str = "/usr/bin/Xorg";
const CLIENT: &str = "/bin/qt-gui";
const MTEV: &str = "/usr/lib/xorg/modules/input/mtev.so";
const OUTPUT: &str = "/qt-frame";
const HEADER: &[u8] = b"QTGUI 4.7.4 10905000 24 1 480 854 1 854 480 854 480 3416\n";
const LENGTH: usize = 854 * 480 * 4;
// FNV-1a of all little-endian RGB32 pixels read back from the original
// X root using Qt 4.7.4 and the unmodified PR1.3 Blue lights JPEG.
const FRAME: u64 = 0xd271_1b15_f6fe_1ed1;
#[cfg(touch)]
#[path = "../fajita/scanout/input/contacts.rs"]
pub mod contacts;
#[cfg(touch)]
#[path = "input.rs"]
pub mod input;
#[cfg(touch)]
#[path = "../fajita/scanout/input/mtev.rs"]
pub mod mtev;
#[cfg(touch)]
#[path = "routing.rs"]
pub mod routing;
#[cfg(touch)]
#[path = "../fajita/scanout/input/touch.rs"]
pub mod touch;

pub mod geometry {
    pub const W: i32 = 1264;
    pub const H: i32 = 2780;
    pub const WIDTH: i32 = 480;
    pub const HEIGHT: i32 = 854;
    pub const VIEW: i32 = (W * HEIGHT + WIDTH / 2) / WIDTH;
    pub const TOP: i32 = (H - VIEW) / 2;
    pub const BOTTOM: i32 = TOP + VIEW - 1;

    pub fn source_y(y: i32) -> i32 {
        ((2 * (y - TOP) + 1) * HEIGHT) / (2 * VIEW)
    }
}

const WIDTH: usize = geometry::W as usize;
const HEIGHT: usize = geometry::H as usize;
const VIEW: usize = geometry::VIEW as usize;
const TOP: usize = geometry::TOP as usize;

fn keymap(uid: u32, args: &[String]) -> bool {
    uid == 1000 && args == ["sh", "-c", XKB]
}

pub fn xkb() -> ! {
    unsafe extern "C" {
        fn getuid() -> u32;
    }
    if keymap(unsafe { getuid() }, &std::env::args().collect::<Vec<_>>()) {
        let _ = Command::new("/usr/bin/xkbcomp")
            .env_clear()
            .args([
                "-w",
                "1",
                "-R/usr/share/X11/xkb",
                "-xkm",
                "-",
                "/tmp/server-0.xkm",
            ])
            .exec();
    }
    std::process::exit(127)
}

pub(crate) fn exec_maps(maps: &str, paths: &[&str]) -> bool {
    paths.iter().all(|name| {
        maps.lines().any(|line| {
            let mut parts = line.split_ascii_whitespace();
            parts.nth(1) == Some("r-xp") && parts.last() == Some(name)
        })
    })
}

pub(crate) struct Process(pub(crate) Child);
impl Process {
    fn launch(path: &str, args: &[&str], out: Stdio) -> Option<Self> {
        Command::new(path)
            .args(args)
            .env_clear()
            .env("DISPLAY", ":0")
            .env("HOME", "/tmp")
            .env("PATH", "/usr/bin:/bin")
            .env("LANG", "C")
            .env("QT_PLUGIN_PATH", "/usr/lib/qt4/plugins")
            .uid(1000)
            .gid(1000)
            .stdin(Stdio::null())
            .stdout(out)
            .stderr(Stdio::null())
            .spawn()
            .ok()
            .map(Self)
    }

    pub(crate) fn alive(&mut self) -> bool {
        matches!(self.0.try_wait(), Ok(None))
    }

    pub(crate) fn maps(&self) -> Option<String> {
        let dir = format!("/proc/{}", self.0.id());
        let status = fs::read_to_string(format!("{dir}/status")).ok()?;
        for label in ["Uid:", "Gid:"] {
            if !status.lines().any(|line| {
                line.split_ascii_whitespace()
                    .eq([label, "1000", "1000", "1000", "1000"])
            }) {
                return None;
            }
        }
        fs::read_to_string(format!("{dir}/maps")).ok()
    }
}
impl Drop for Process {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

pub(crate) fn signature(data: &[u8]) -> u64 {
    data.iter().fold(0xcbf2_9ce4_8422_2325, |v, x| {
        (v ^ *x as u64).wrapping_mul(0x100_0000_01b3)
    })
}

fn root_frame(data: &[u8]) -> Option<&[u8]> {
    let pixels = data.strip_prefix(HEADER)?;
    (pixels.len() == LENGTH && signature(pixels) == FRAME).then_some(pixels)
}

// Rotate the original landscape X root clockwise. Keep the exact pixel
// centres for both directions and leave the physical margins black.
pub fn landscape(x: usize, y: usize) -> Option<(usize, usize)> {
    if x >= WIDTH || !(TOP..TOP + VIEW).contains(&y) {
        return None;
    }
    let u = (2 * x + 1) * 480 / (2 * WIDTH);
    Some((geometry::source_y(y as i32) as usize, 479 - u))
}

pub fn paint(pixels: &mut [u32], stride: usize, root: &[u8]) {
    // The panel is wider than twice the source. Render each distinct
    // line once in cached memory and copy it to the write-combined page.
    let mut line = [0u32; WIDTH];
    let mut previous = None;
    for (y, row) in pixels.chunks_exact_mut(stride).take(HEIGHT).enumerate() {
        let Some((sx, _)) = landscape(0, y) else {
            row[..WIDTH].fill(0);
            continue;
        };
        if previous != Some(sx) {
            for (x, dst) in line.iter_mut().enumerate() {
                let (_, sy) = landscape(x, y).unwrap();
                let i = (sy * 854 + sx) * 4;
                *dst = u32::from_le_bytes([root[i], root[i + 1], root[i + 2], 0]);
            }
            previous = Some(sx);
        }
        row[..WIDTH].copy_from_slice(&line);
    }
}

pub struct Session {
    client: Process,
    server: Process,
    frame: Vec<u8>,
    #[cfg(touch)]
    pub panel: input::Panel,
}

impl Session {
    pub fn launch() -> Result<Self, u8> {
        #[cfg(touch)]
        let panel = input::Panel::create().map_err(|_| 1)?;
        let mut server = Process::launch(
            XORG,
            &[
                ":0",
                "-dpi",
                "254",
                "+bs",
                "-noreset",
                "-nocursor",
                "-fp",
                "built-ins",
            ],
            Stdio::null(),
        )
        .ok_or(1)?;
        let start = Instant::now();
        loop {
            if !server.alive() || start.elapsed() >= Duration::from_secs(4) {
                return Err(2);
            }
            if fs::metadata("/tmp/.X11-unix/X0").is_ok_and(|m| m.file_type().is_socket()) {
                break;
            }
            sleep(Duration::from_millis(20));
        }
        // Only the inherited stdout descriptor can write this root-owned file.
        let output = File::create_new(OUTPUT).map_err(|_| 3)?;
        let mut client = Process::launch(CLIENT, &[], output.into()).ok_or(3)?;
        let bytes = HEADER.len() + LENGTH;
        loop {
            if !server.alive() {
                return Err(4);
            }
            if !client.alive() {
                return Err(5);
            }
            if fs::metadata(OUTPUT).is_ok_and(|m| m.len() >= bytes as u64) {
                break;
            }
            if start.elapsed() >= Duration::from_secs(8) {
                return Err(6);
            }
            sleep(Duration::from_millis(20));
        }
        #[cfg(touch)]
        if !panel.opened_by(server.0.id()) {
            return Err(7);
        }
        let maps = server.maps().ok_or(7)?;
        if !exec_maps(
            &maps,
            &[
                XORG,
                "/usr/lib/xorg/modules/drivers/dummy_drv.so",
                "/usr/lib/xorg/modules/libfb.so",
                "/usr/lib/xorg/modules/extensions/libextmod.so",
                "/usr/lib/xorg/modules/extensions/librecord.so",
            ],
        ) || exec_maps(&maps, &[MTEV]) != cfg!(touch)
        {
            return Err(7);
        }
        if !exec_maps(
            &client.maps().ok_or(8)?,
            &[
                CLIENT,
                "/lib/libQtGui.so.4",
                "/lib/libQtCore.so.4",
                "/lib/libX11.so.6",
                "/usr/lib/qt4/plugins/imageformats/libqjpeg.so",
            ],
        ) {
            return Err(8);
        }
        let mut frame = Vec::with_capacity(bytes + 1);
        File::open(OUTPUT)
            .and_then(|f| f.take(bytes as u64 + 1).read_to_end(&mut frame))
            .map_err(|_| 9)?;
        root_frame(&frame).ok_or(9)?;
        Ok(Self {
            client,
            server,
            frame,
            #[cfg(touch)]
            panel,
        })
    }

    #[cfg(desktop)]
    pub(crate) fn handoff(self) -> (Process, input::Panel) {
        drop(self.client);
        (self.server, self.panel)
    }

    pub fn paint(&self, pixels: &mut [u32], stride: usize) {
        paint(pixels, stride, &self.frame[HEADER.len()..]);
    }

    #[cfg(live)]
    pub fn is_wallpaper(&self, root: &[u8]) -> bool {
        root.len() == LENGTH
            && root
                .chunks_exact(4)
                .zip(self.frame[HEADER.len()..].chunks_exact(4))
                .all(|(x, y)| x[..3] == y[..3])
    }

    #[cfg(live)]
    pub fn playing(&mut self) -> bool {
        self.alive()
            && self.client.maps().is_some_and(|maps| {
                exec_maps(&maps, &["/usr/lib/qt4/plugins/imageformats/libqgif.so"])
            })
    }

    pub fn alive(&mut self) -> bool {
        self.server.alive() && self.client.alive()
    }
}

pub fn summary(step: u8) -> String {
    let hash = if step == 10 { FRAME } else { 0 };
    format!(" G{step} Y{hash:016x}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_fixed_xkb_command_only() {
        let mut args = vec!["sh".into(), "-c".into(), XKB.into()];
        assert!(keymap(1000, &args));
        assert!(!keymap(0, &args));
        args[2].push('\n');
        assert!(!keymap(1000, &args));
    }

    #[test]
    fn executable_segments_must_match_exactly() {
        let row = "000-000 r-xp 0 0:0 1 /usr/bin/Xorg";
        assert!(exec_maps(row, &[XORG]));
        assert!(!exec_maps(row, &[XORG, CLIENT]));
        assert!(!exec_maps(&row.replace("r-xp", "r--p"), &[XORG]));
        assert!(!exec_maps(&format!("{row} (deleted)"), &[XORG]));
    }

    #[test]
    fn reject_a_visible_but_unpainted_qt_window() {
        let mut data = HEADER.to_vec();
        data.extend([0xc8, 0xd0, 0xd4, 0xff].repeat(854 * 480));
        assert_eq!(signature(&data[HEADER.len()..]), 0xf5e6_dde3_e85f_0925);
        assert!(root_frame(&data).is_none());
        assert!(root_frame(&data[..data.len() - 1]).is_none());
        assert!(summary(10).ends_with("d2711b15f6fe1ed1"));
    }

    #[test]
    fn every_pixel_keeps_the_same_centres_and_black_margins() {
        assert_eq!((TOP, TOP + VIEW - 1), (265, 2513));
        let stride = WIDTH + 7;
        let mut dst = vec![0xffff_ffff; HEIGHT * stride];
        let root: Vec<_> = (0..854 * 480u32)
            .flat_map(|i| (i | 0xff000000).to_le_bytes())
            .collect();
        paint(&mut dst, stride, &root);
        for x in 0..WIDTH {
            for y in [264, 2514] {
                assert_eq!(landscape(x, y), None);
                assert_eq!(dst[y * stride + x], 0);
            }
            assert_eq!(landscape(x, 265).unwrap().0, 0);
            assert_eq!(landscape(x, 2513).unwrap().0, 853);
        }
        assert_eq!(landscape(WIDTH, 265), None);
        assert_eq!(dst[265 * stride], 479 * 854);
        assert_eq!(dst[2513 * stride + 1263], 853);
        for (y, row) in dst.chunks_exact(stride).enumerate() {
            for (x, &pixel) in row[..WIDTH].iter().enumerate() {
                let expected = if (265..2514).contains(&y) {
                    let col = (2 * (y - 265) + 1) * 854 / (2 * 2249);
                    let line = 479 - (2 * x + 1) * 480 / (2 * 1264);
                    (line * 854 + col) as u32
                } else {
                    0
                };
                assert_eq!(pixel, expected);
            }
            assert!(row[WIDTH..].iter().all(|v| *v == u32::MAX));
        }
    }
}

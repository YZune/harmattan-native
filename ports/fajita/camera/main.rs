// SPDX-License-Identifier: GPL-2.0-only
//! On-demand CAMSS worker. No files, images or requests from the USB host.
mod camss;
mod flash;
mod pixels;
#[cfg(probe)]
mod probe;
use pixels::Mode;
use std::fs;
use std::io::{Error, Read, Result, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::time::Duration;

fn authorized(s: &UnixStream) -> bool {
    unsafe extern "C" {
        fn getsockopt(fd: i32, level: i32, name: i32, value: *mut i32, len: *mut u32) -> i32;
    }
    let mut peer = [0; 3];
    let mut len = 12;
    if unsafe { getsockopt(s.as_raw_fd(), 1, 17, peer.as_mut_ptr(), &mut len) } != 0
        || len != 12
        || peer[0] <= 1
        || peer[1..] != [1000, 1000]
    {
        return false;
    }
    let Ok(maps) = fs::read_to_string(format!("/proc/{}/maps", peer[0])) else {
        return false;
    };
    maps.lines()
        .any(|l| l.ends_with(" /usr/bin/camera-ui") && l.contains(" r-xp "))
}
fn illuminated(
    camera: &mut camss::Camera,
    leds: flash::Pulse<'_>,
    isp: &pixels::Isp,
    out: &mut [u8],
    photo: &mut [u8],
) -> Result<(u32, u64)> {
    // Apply the short integration before arming. VFE timestamps
    // are CLOCK_MONOTONIC at completion. Synchronize to a fresh
    // buffer after the sensor's delayed control update.
    let settled = flash::monotonic_us()? + 190_000;
    let mut finish = 0;
    let mut period = 0;
    for _ in 0..8 {
        let prev = finish;
        camera.read(250, |_, _, at| finish = at)?;
        period = finish.saturating_sub(prev);
        if prev != 0 && finish >= settled {
            break;
        }
    }
    if finish < settled {
        return Err(Error::other("settling"));
    }
    // Do not extend the safety timer to cover a mode change.
    let target = flash::start_us(finish, period)?;
    #[cfg(probe)]
    println!("DRIVER camera period_us={period}");
    leds.run(Some(target), |on, pulse| {
        for _ in 0..3 {
            let elapsed = flash::monotonic_us()?.saturating_sub(on);
            if elapsed >= flash::LAST_US {
                break;
            }
            let mut age = None;
            let wait = (flash::LAST_US - elapsed).div_ceil(1000) as i32;
            let seq = camera.read(wait, |data, stride, completed| {
                let us = completed.saturating_sub(on);
                if (flash::FIRST_US..=flash::LAST_US).contains(&us) {
                    age = Some(pulse.finish().map(|_| {
                        isp.capture(data, stride, true, photo, out);
                        us
                    }));
                }
            })?;
            if let Some(us) = age {
                return Ok((seq, us?));
            }
        }
        Err(Error::other("exposure window"))
    })
}
#[derive(Default)]
struct Autofocus {
    lens: Option<camss::lens::Lens>,
    search: pixels::Search,
    meter_after: u64,
    #[cfg(probe)]
    samples: u32,
    #[cfg(probe)]
    usable: u32,
    #[cfg(probe)]
    changes: u32,
    #[cfg(probe)]
    held: u32,
}
impl Autofocus {
    fn open(&mut self) {
        match camss::lens::Lens::open() {
            Ok(lens) => self.lens = Some(lens),
            Err(e) => println!("DRIVER camera focus_unavailable={e}"),
        }
    }
    fn drive(&mut self, target: Option<u16>) {
        if let (Some(lens), Some(pos)) = (&mut self.lens, target) {
            if pos == lens.position {
                return;
            }
            if let Err(e) = lens.move_to(pos) {
                println!("DRIVER camera focus_stopped={e}");
                self.lens = None;
                self.search = pixels::Search::default();
            } else {
                #[cfg(probe)]
                {
                    self.changes += 1;
                }
            }
        }
    }
    fn preview(&mut self, data: &[u8], stride: usize, at: u64) {
        let Some(lens) = self.lens.as_ref() else {
            return;
        };
        if at < self.meter_after || !lens.settled(at) {
            return;
        }
        let d = pixels::detail(data, stride);
        #[cfg(probe)]
        {
            self.samples += 1;
            self.usable += d.usable() as u32;
        }
        let next = self.search.sample(at, lens.position, d);
        self.drive(next);
    }
    fn check_position(&mut self) {
        if let Some(lens) = self.lens.as_ref() {
            if let Err(e) = lens.verify() {
                println!("DRIVER camera focus_stopped={e}");
                self.lens = None;
                self.search = pixels::Search::default();
            } else {
                #[cfg(probe)]
                {
                    self.held += 1;
                    println!("DRIVER camera focus_held=1");
                }
            }
        }
    }
    fn shutter(&mut self) -> Result<()> {
        // Complete an interrupted search at the strongest measured point.
        // No movement during full-array integration or the flash window.
        let best = self.search.interrupt(flash::monotonic_us()?);
        self.drive(best);
        if let Some(lens) = &self.lens {
            lens.before_capture()?;
        }
        Ok(())
    }
}

fn stream(mut s: UnixStream, flash: &mut flash::Flash) -> Result<()> {
    if !authorized(&s) {
        return Err(Error::other("peer"));
    }
    let timeout = Some(Duration::from_millis(1800));
    s.set_read_timeout(timeout)?;
    s.set_write_timeout(timeout)?;
    let mut camera = None;
    let mut focus = Autofocus::default();
    let mut out = vec![0u8; pixels::SIZE];
    let mut photo = Vec::new();
    let mut isp = pixels::Isp::new();
    let mut preview = pixels::Preview::default();
    let mut frames = 0u64;
    #[cfg(probe)]
    let mut live = probe::Live::default();
    let mut held = 0;
    loop {
        // See source::pull in the ARM32 adapter. Only the first byte can
        // arm a still. A partial request never starts a capture.
        let mut packet = [0u8; 3 + 11 * 8];
        match s.read(&mut packet) {
            Ok(0) => break,
            Ok(n) => s.read_exact(&mut packet[n..])?,
            Err(e)
                if matches!(
                    e.kind(),
                    std::io::ErrorKind::TimedOut | std::io::ErrorKind::WouldBlock
                ) =>
            {
                break;
            }
            Err(e) => return Err(e),
        }
        let request = packet[0];
        #[cfg(probe)]
        {
            if frames == 0 {
                live.start(&packet[75..], flash::monotonic_us()?);
            }
            live.view(&packet[3..75]);
        }
        match packet[1] {
            0 => {}
            7 | 8 if frames != 0 => {
                held = 0;
                println!(
                    "DRIVER flash image_match={} image_luma={}",
                    (packet[1] == 7) as u8,
                    packet[2]
                );
            }
            _ => return Err(Error::other("ack")),
        }
        if request == 9 && held > 0 {
            held -= 1;
            s.write_all(&out)?;
            continue;
        }
        if !(1..=6).contains(&request) {
            return Err(Error::other("request"));
        }
        let camera = match &mut camera {
            Some(c) => c,
            None => camera.insert(camss::Camera::open()?),
        };
        let mut controls = None;
        #[cfg(probe)]
        let luma = |frame: &[u8]| {
            let y = frame[1..].iter().step_by(32);
            y.clone().map(|v| *v as usize).sum::<usize>() / y.count()
        };
        #[cfg(probe)]
        let before = if request > 1 { luma(&out) } else { 0 };
        let still = request > 1;
        if still {
            if frames == 0 {
                return Err(Error::other("still before preview"));
            }
            #[cfg(probe)]
            live.shutter(flash::monotonic_us()?);
            focus.shutter()?;
            held = 3;
            photo.resize(pixels::PHOTO, 0);
            camera.start(Mode::Native, isp.exposure())?;
            focus.check_position();
        } else {
            held = 0;
            camera.start(Mode::Preview, isp.exposure())?;
        }
        let lit = if still {
            let saved = isp.exposure();
            let mut changed = false;
            let lit = flash.capture(request, isp.dark(), |leds| {
                changed = true;
                let (lines, gain) = isp.flash_exposure();
                camera.exposure(lines, gain)?;
                illuminated(camera, leds, &isp, &mut out, &mut photo)
            });
            if changed {
                camera.exposure(saved.0, saved.1)?;
            }
            lit
        } else {
            None
        };
        let seq = if let Some((seq, us)) = lit {
            #[cfg(probe)]
            println!(
                "DRIVER flash luma_before={before} luma_capture={}",
                luma(&photo)
            );
            println!("DRIVER flash seq={seq} frame_us={us}");
            seq
        } else if still {
            // A full-resolution unlit photo must also come from a new exposure.
            let shutter = flash::monotonic_us()?;
            let mut selected = None;
            for _ in 0..8 {
                let mut done = false;
                let seq = camera.read(350, |data, stride, completed| {
                    if completed >= shutter + 100_000 {
                        isp.capture(data, stride, false, &mut photo, &mut out);
                        done = true;
                    }
                })?;
                if done {
                    selected = Some(seq);
                    break;
                }
            }
            selected.ok_or_else(|| Error::other("stale photo"))?
        } else {
            let mut selected = None;
            for attempt in 0..3 {
                let mut accepted = false;
                let seq =
                    camera.read(if attempt == 0 { 1500 } else { 150 }, |data, stride, at| {
                        let reading = pixels::meter(Mode::Preview, data, stride);
                        if !preview.accept(reading) {
                            return;
                        }
                        accepted = true;
                        #[cfg(probe)]
                        live.sensor(at);
                        // Let exposure changes propagate before metering.
                        // Hold gain and integration constant across the sweep.
                        if frames % 4 == 0 && !focus.search.busy() {
                            let previous = isp.exposure();
                            let next = isp.adjust(reading);
                            if previous != next {
                                controls = Some(next);
                                focus.meter_after = at + 120_000;
                            }
                        }
                        focus.preview(data, stride, at);
                        isp.convert(data, stride, &mut out);
                        #[cfg(probe)]
                        live.luma(luma(&out) as u32);
                    })?;
                if accepted {
                    selected = Some(seq);
                    break;
                }
            }
            selected.ok_or_else(|| Error::other("empty preview"))?
        };
        if let Some((lines, gain)) = controls {
            camera.exposure(lines, gain)?;
        }
        s.write_all(&out)?;
        // Let the wrapper negotiate the first frame while the actuator
        // powers up. The next request (including a shutter) waits for it.
        if frames == 0 {
            focus.open();
        }
        if still {
            #[cfg(probe)]
            {
                let edge = pixels::WIDTH * 2 * 128;
                println!("DRIVER camera before_y={before} review_y={}", luma(&out));
                println!(
                    "DRIVER camera native_seq={seq} bytes={} y={} top={} bottom={}",
                    photo.len(),
                    luma(&photo),
                    luma(&photo[..edge]),
                    luma(&photo[photo.len() - edge..])
                );
            }
            s.write_all(&photo)?;
            // Restart the live route while PR1.3 encodes the native image.
            // Retain only the small copy for any selector renegotiation.
            camera.start(Mode::Preview, isp.exposure())?;
            focus.check_position();
        }
        frames += 1;
        if matches!(frames, 1 | 30 | 120) {
            println!("DRIVER camera frames={frames} seq={seq}");
        }
    }
    #[cfg(probe)]
    println!(
        "DRIVER camera focus_samples={} usable={} moves={}",
        focus.samples, focus.usable, focus.changes
    );
    #[cfg(probe)]
    if focus.lens.is_none()
        || focus.samples == 0
        || focus.held != 4
        || (focus.usable == 0 && focus.changes != 0)
    {
        return Err(Error::other("focus-probe"));
    }
    println!("DRIVER camera rejected={}", preview.skipped);
    drop(focus);
    drop(camera);
    #[cfg(probe)]
    live.report();
    println!("DRIVER camera stop={frames}");
    Ok(())
}
fn main() -> Result<()> {
    #[cfg(probe)]
    if std::env::args().nth(1).as_deref() == Some("check-photo") {
        return probe::watch();
    }
    let path = "/run/camss";
    let listener = UnixListener::bind(path)?;
    std::os::unix::fs::chown(path, None, Some(1000))?;
    fs::set_permissions(path, fs::Permissions::from_mode(0o660))?;
    println!("DRIVER camera ready=1");
    #[cfg(probe)]
    std::thread::spawn(|| {
        use std::os::unix::process::CommandExt;
        let _ = std::process::Command::new("/bin/camss")
            .arg("check-photo")
            .gid(1000)
            .uid(1000)
            .status();
    });
    let mut flash = flash::Flash::default();
    for socket in listener.incoming().flatten() {
        if let Err(e) = stream(socket, &mut flash) {
            println!("DRIVER camera error={e}");
        }
    }
    Ok(())
}

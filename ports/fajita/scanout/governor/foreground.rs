// SPDX-License-Identifier: GPL-2.0-or-later
//! Walk the viewable children in XQueryTree order (bottom to top). This is
//! observation for the governor only. mcompositor still owns focus and stacking.
#![forbid(unsafe_code)]

#[repr(C)]
#[derive(Default)]
pub struct Foreground {
    window: u64,
    pid: u64,
    canvas_width: i32,
    canvas_height: i32,
}

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct WindowInfo {
    window: u64,
    width: i32,
    height: i32,
    depth: i32,
    input_output: i32,
    override_redirect: i32,
    home: i32,
    keyboard: i32,
    lock_surface: i32,
}

impl Foreground {
    pub fn observe(&mut self, w: &WindowInfo, lookup: impl FnOnce(u64) -> u64) {
        if w.input_output == 0
            || w.override_redirect != 0
            || w.width != self.canvas_width
            || w.height != self.canvas_height
        {
            return;
        }
        // Home obscures everything below it, even if its own PID is present.
        if w.home != 0 {
            self.window = 0;
            self.pid = 0;
        } else if w.keyboard == 0 && w.lock_surface == 0 && w.depth != 32 {
            // Query late. An overlay must not consume a PID watch slot, and
            // a client without a PID must not obscure a known foreground app.
            let pid = lookup(w.window);
            if pid != 0 {
                self.window = w.window;
                self.pid = pid;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn overlays_do_not_need_pid_lookups_and_home_clears_lower_apps() {
        for (width, height) in [(854, 480), (480, 854)] {
            let mut scan = Foreground {
                canvas_width: width,
                canvas_height: height,
                ..Foreground::default()
            };
            let app = WindowInfo {
                window: 100,
                width,
                height,
                depth: 24,
                input_output: 1,
                ..WindowInfo::default()
            };
            scan.observe(&app, |w| w + 1);
            for overlay in [
                WindowInfo {
                    input_output: 0,
                    ..app
                },
                WindowInfo {
                    override_redirect: 1,
                    home: 1,
                    ..app
                },
                WindowInfo {
                    width: width - 1,
                    home: 1,
                    ..app
                },
                WindowInfo {
                    height: height + 1,
                    ..app
                },
                WindowInfo { keyboard: 1, ..app },
                WindowInfo {
                    lock_surface: 1,
                    ..app
                },
                WindowInfo { depth: 32, ..app },
            ] {
                scan.observe(&overlay, |_| unreachable!());
                assert_eq!((scan.window, scan.pid), (100, 101));
            }
            let above = WindowInfo { window: 200, ..app };
            scan.observe(&above, |_| 0);
            assert_eq!((scan.window, scan.pid), (100, 101));
            scan.observe(
                &WindowInfo {
                    home: 1,
                    depth: 32,
                    ..app
                },
                |_| unreachable!(),
            );
            assert_eq!((scan.window, scan.pid), (0, 0));
            scan.observe(&above, |_| 456);
            assert_eq!((scan.window, scan.pid), (200, 456));
        }
    }
}

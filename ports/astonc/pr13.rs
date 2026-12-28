// SPDX-License-Identifier: GPL-2.0-only
//! Exercise the actual PR1.3 loader and QtCore without starting a shell or GUI.
const LOADER: &str = "/lib/ld-linux.so.3";
const QT: &str = "/bin/qt-smoke";
const VERSION: &str = "retail libc=2.10.1 Qt=4.7.4 pointer=4";
const LIBC: &str = "GNU C Library (maemo eglibc 2.10-0maemo20+0m7) stable release version 2.10.1,";

fn imports(list: &str) -> bool {
    ["libQtCore.so.4", "libc.so.6", "libpthread.so.0"]
        .iter()
        .all(|name| {
            let expected = format!("/lib/{name}");
            let mut entries = list
                .lines()
                .map(|line| line.split_whitespace())
                .filter(|row| row.clone().next() == Some(*name));
            let Some(mut row) = entries.next() else {
                return false;
            };
            row.nth(1) == Some("=>")
                && row.next() == Some(expected.as_str())
                && entries.next().is_none()
        })
}

fn event_time(output: &str) -> Option<u32> {
    let mut lines = output.lines();
    if lines.next()? != VERSION || lines.next()? != "thread=ok" {
        return None;
    }
    let elapsed = lines
        .next()?
        .strip_prefix("qt_event_loop rc=0 elapsed_ms=")?
        .parse::<u32>()
        .ok()?;
    if (90..=5000).contains(&elapsed)
        && lines.next()? == "HARMATTAN_QTCORE_OK"
        && lines.next().is_none()
    {
        Some(elapsed)
    } else {
        None
    }
}

#[derive(Default)]
pub struct ResultSet {
    passed: u8,
    elapsed: u32,
    error: i32,
}

impl ResultSet {
    fn check(
        &mut self,
        mut run: impl FnMut(&str, &[&str]) -> Result<String, i32>,
    ) -> Result<(), i32> {
        run(LOADER, &["--verify", QT])?;
        self.passed = 1;
        if !imports(&run(LOADER, &["--list", QT])?) {
            return Err(1101);
        }
        self.passed = 2;
        if !run("/lib/libc.so.6", &[])?.starts_with(LIBC) {
            return Err(1102);
        }
        self.passed = 3;
        if run(QT, &["--version-only"])?.trim_end() != VERSION {
            return Err(1103);
        }
        self.passed = 4;
        self.elapsed = event_time(&run(QT, &[])?).ok_or(1104)?;
        self.passed = 5;
        Ok(())
    }

    #[cfg(not(test))]
    pub fn run() -> Self {
        let mut result = Self::default();
        if let Err(code) = result.check(super::execute) {
            result.error = code;
        }
        result
    }

    pub fn ok(&self) -> bool {
        self.passed == 5 && self.error == 0
    }

    pub fn summary(&self) -> String {
        format!(" P{} T{} X{}", self.passed, self.elapsed, self.error)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const LIST: &str = " libQtCore.so.4 => /lib/libQtCore.so.4 (0)\n libc.so.6 => /lib/libc.so.6 (0)\n libpthread.so.0 => /lib/libpthread.so.0 (0)\n";
    fn response(ms: u32) -> String {
        format!("{VERSION}\nthread=ok\nqt_event_loop rc=0 elapsed_ms={ms}\nHARMATTAN_QTCORE_OK\n")
    }
    #[test]
    fn pinned_paths_only() {
        assert!(imports(LIST));
        assert!(!imports(&LIST.replace("/lib/libc", "/tmp/libc")));
        assert!(!imports(
            &LIST.replace("libpthread.so.0", "libpthread.so.1")
        ));
        assert!(!imports(&LIST.repeat(2)));
    }
    #[test]
    fn qt_requires_a_thread_and_a_bounded_timer() {
        for ms in [90, 120, 5000] {
            assert_eq!(event_time(&response(ms)), Some(ms));
        }
        for bad in [
            response(89),
            response(5001),
            response(120).replace("thread=ok", ""),
            response(120).replace("rc=0", "rc=1"),
            response(120).replace("4.7.4", "4.8.1"),
            response(120).replace("pointer=4", "pointer=8"),
            response(120) + "extra",
        ] {
            assert_eq!(event_time(&bad), None);
        }
    }
    #[test]
    fn stop_on_first_bad_result() {
        for bad in 0..=5 {
            let mut result = ResultSet::default();
            let mut i = 0;
            let responses = [
                String::new(),
                LIST.into(),
                LIBC.into(),
                VERSION.into(),
                response(120),
            ];
            result.error = result
                .check(|_, _| {
                    let n = i;
                    i += 1;
                    if n == bad {
                        Err(10)
                    } else {
                        Ok(responses[n].clone())
                    }
                })
                .err()
                .unwrap_or(0);
            assert_eq!(i, (bad + 1).min(5));
            assert_eq!(result.passed as usize, bad);
            assert_eq!(result.ok(), bad == 5);
            if result.ok() {
                assert_eq!(result.summary(), " P5 T120 X0");
            }
        }
    }
}

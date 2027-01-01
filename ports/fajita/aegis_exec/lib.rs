// SPDX-License-Identifier: GPL-2.0-or-later
//! Argument and user-mapping policy for the PR1.3 aegis-exec compatibility shim.
//! Retail Upstart jobs invoke aegis-exec with `-s`, `-u <user>`, `-l <shell-cmd>`,
//! or direct argv commands. Mainline Linux 7.3.9 lacks the Aegis LSM, so we drop
//! to the requested standard Unix UID/GID and execute the target command directly.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

mod activation;
#[path = "../upstart/session_address.rs"]
mod session_address;
#[cfg(any(test, pr13_overlay))]
mod settings;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Publication<'a> {
    address: &'a [u8],
    pid: &'a [u8],
}

// The original xsession/dbus job owns these files. Never evaluate their
// contents as shell or copy unverified command text into the environment.
fn session_pid(number: &[u8]) -> Option<i32> {
    let pid = number.strip_suffix(b"\n")?;
    if !pid.iter().all(u8::is_ascii_digit) || pid.first() == Some(&b'0') {
        return None;
    }
    let value = core::str::from_utf8(pid).ok()?.parse::<i32>().ok()?;
    (value > 1).then_some(value)
}

fn publication<'a>(export: &'a [u8], number: &'a [u8]) -> Option<Publication<'a>> {
    let address = export
        .strip_prefix(b"export DBUS_SESSION_BUS_ADDRESS=")?
        .strip_suffix(b"\n")?;
    session_pid(number)?;
    let pid = number.strip_suffix(b"\n")?;
    if !session_address::session_address(address) {
        return None;
    }
    Some(Publication { address, pid })
}

#[derive(Debug, PartialEq, Eq)]
enum Action {
    Done,
    Print,
    Reject,
}

fn session(args: &[&[u8]], published: Option<Publication>, env: Option<Publication>) -> Action {
    match args {
        // The retail settings can be present before there is a bus to export.
        [b"--sh-syntax"] | [b"--sh-syntax", b"--with-ulimit"] => {
            if published.is_some() {
                Action::Print
            } else {
                Action::Done
            }
        }
        [b"--set-dbus"] if published.is_some() && published == env => Action::Done,
        [
            b"--remove",
            b"DBUS_SESSION_BUS_ADDRESS" | b"DBUS_SESSION_BUS_PID" | b"DBUS_SESSION_BUS_WINDOWID",
        ] if published.is_none() => Action::Done,
        _ => Action::Reject,
    }
}

pub const USER_UID: u32 = 1000;
pub const USER_GID: u32 = 1000;
pub const PULSE_UID: u32 = 1002;
pub const PULSE_GID: u32 = 1002;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Parsed {
    pub uid: u32,
    pub gid: u32,
    pub login_shell: bool,
    pub cmd_index: usize,
}

impl Parsed {
    fn shell_argv0(self) -> Option<&'static core::ffi::CStr> {
        // The retail -l prefix makes /bin/sh read /etc/profile. It publishes
        // DISPLAY for user jobs such as the original Qt clipboard manager.
        match (self.login_shell, self.uid) {
            (true, USER_UID) => Some(c"-sh"),
            (true, _) => Some(c"sh"),
            (false, _) => None,
        }
    }
}

fn map_user(name: &[u8]) -> Option<(u32, u32)> {
    match name {
        b"user" => Some((USER_UID, USER_GID)),
        b"pulse" => Some((PULSE_UID, PULSE_GID)),
        b"root" => Some((0, 0)),
        _ => None,
    }
}

pub fn parse_args<'a>(args: &[&'a [u8]]) -> Result<Parsed, i32> {
    if args.is_empty() {
        return Err(2);
    }
    let mut uid = 0u32;
    let mut gid = 0u32;
    let mut login_shell = false;
    let mut i = 1usize; // Skip argv[0].
    while i < args.len() {
        let arg = args[i];
        if arg == b"--" {
            i += 1;
            break;
        }
        if arg == b"-s" || arg == b"-d" {
            i += 1;
            continue;
        }
        if arg == b"-l" {
            login_shell = true;
            i += 1;
            continue;
        }
        if arg == b"-u" {
            let Some(user) = args.get(i + 1) else {
                return Err(2);
            };
            let Some((u, g)) = map_user(user) else {
                return Err(3);
            };
            uid = u;
            gid = g;
            i += 2;
            continue;
        }
        if arg == b"-A" {
            if args.get(i + 1).is_none() {
                return Err(2);
            }
            i += 2;
            continue;
        }
        if arg.starts_with(b"-") {
            return Err(4);
        }
        break;
    }
    if i >= args.len() || args[i].is_empty() {
        return Err(5);
    }
    // Without -l, allow either absolute paths or bare program names (PATH lookup),
    // rejecting parent-directory traversal components.
    if !login_shell && args[i].split(|&b| b == b'/').any(|part| part == b"..") {
        return Err(6);
    }
    Ok(Parsed {
        uid,
        gid,
        login_shell,
        cmd_index: i,
    })
}

#[cfg(not(test))]
mod ffi {
    use super::*;
    use core::ffi::c_char;

    pub(super) unsafe fn c_bytes<'a>(ptr: *const c_char) -> Option<&'a [u8]> {
        if ptr.is_null() {
            return None;
        }
        let mut len = 0usize;
        while len < 4096 {
            // SAFETY: Bounded scan inside caller-owned NUL-terminated argv string.
            if unsafe { *ptr.add(len) } == 0 {
                return Some(unsafe { core::slice::from_raw_parts(ptr.cast::<u8>(), len) });
            }
            len += 1;
        }
        None
    }

    unsafe extern "C" {
        pub(super) fn aegis_read(path: *const c_char, out: *mut u8, size: usize) -> i32;
        fn getenv(name: *const c_char) -> *const c_char;
        fn aegis_publish(
            address: *const u8,
            address_len: i32,
            pid: *const u8,
            pid_len: i32,
            print: i32,
        ) -> i32;
    }

    // Read only the publisher's fixed paths. A missing address is normal
    // before the session starts and after the original post-stop cleanup.
    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn aegis_environment(argc: i32, argv: *const *const c_char) -> i32 {
        if !(0..=2).contains(&argc) {
            return 126;
        }
        let mut addr = [0; 160];
        let mut number = [0; 16];
        let len = unsafe {
            aegis_read(
                c"/tmp/session_bus_address.user".as_ptr(),
                addr.as_mut_ptr(),
                addr.len(),
            )
        };
        let state = if len == 0 {
            None
        } else {
            let n = unsafe {
                aegis_read(
                    c"/tmp/dbus-info-pid".as_ptr(),
                    number.as_mut_ptr(),
                    number.len(),
                )
            };
            let Some(value) = addr
                .get(..len as usize)
                .zip(number.get(..n as usize))
                .and_then(|(a, b)| publication(a, b))
            else {
                return 126;
            };
            Some(value)
        };
        // NULL argv requests the validated address for an aegis-exec child.
        if !argv.is_null() {
            let mut args: [&[u8]; 2] = [b""; 2];
            for (i, arg) in args.iter_mut().enumerate().take(argc as usize) {
                let Some(bytes) = (unsafe { c_bytes(*argv.add(i)) }) else {
                    return 126;
                };
                *arg = bytes;
            }
            let env = unsafe {
                c_bytes(getenv(c"DBUS_SESSION_BUS_ADDRESS".as_ptr()))
                    .zip(c_bytes(getenv(c"DBUS_SESSION_BUS_PID".as_ptr())))
                    .map(|(address, pid)| Publication { address, pid })
            };
            let args = &args[..argc as usize];
            #[cfg(pr13_overlay)]
            {
                let job = unsafe { c_bytes(getenv(c"UPSTART_JOB".as_ptr())) };
                if let Some(rc) = settings::apply(args, job, state.is_some()) {
                    return rc;
                }
            }
            match session(args, state, env) {
                Action::Done => return 0,
                Action::Reject => return 126,
                Action::Print => {}
            }
        }
        let Some(value) = state else { return 0 };
        // The C binding consumes both slices synchronously.
        unsafe {
            aegis_publish(
                value.address.as_ptr(),
                value.address.len() as i32,
                value.pid.as_ptr(),
                value.pid.len() as i32,
                i32::from(!argv.is_null()),
            )
        }
    }

    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn aegis_parse(
        argc: i32,
        argv: *mut *const c_char,
        out_uid: &mut u32,
        out_gid: &mut u32,
        out_shell: &mut *const c_char,
        out_index: &mut i32,
        relay: &mut i32,
    ) -> i32 {
        if argc <= 0 || argv.is_null() || argc > 128 {
            return 2;
        }
        let mut slices: [&[u8]; 128] = [b""; 128];
        let count = argc as usize;
        for i in 0..count {
            // SAFETY: count <= 128 and bounded by argc.
            let ptr = unsafe { *argv.add(i) };
            let Some(bytes) = (unsafe { c_bytes(ptr) }) else {
                return 2;
            };
            slices[i] = bytes;
        }
        match parse_args(&slices[..count]) {
            Ok(parsed) => {
                let job = unsafe { c_bytes(getenv(c"UPSTART_JOB".as_ptr())) };
                *relay = i32::from(activation::session_command(job, &slices[..count]));
                #[cfg(all(daily, pr13_overlay))]
                if *relay != 0 {
                    // Only the original xsession/dbus login command matches.
                    // Loading the peer adapter in the shell would consume its
                    // one-shot preload before dbus-daemon starts.
                    let login = c"export LD_PRELOAD=/usr/lib/libfajita-call-peer.so\nexec dbus-daemon --session --nofork --print-address=5 --print-pid=6";
                    // SAFETY: main passes a writable argv. parse_args verified
                    // the command index and the replacement has static storage.
                    unsafe { *argv.add(parsed.cmd_index) = login.as_ptr() };
                }
                *out_uid = parsed.uid;
                *out_gid = parsed.gid;
                *out_shell = parsed
                    .shell_argv0()
                    .map_or(core::ptr::null(), |s| s.as_ptr());
                *out_index = parsed.cmd_index as i32;
                0
            }
            Err(code) => code,
        }
    }
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    unsafe { abort() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn original_bus_session_lifecycle() {
        let published = publication(b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus,guid=0123456789abcdef0123456789abcdef\n", b"73\n");
        assert!(published.is_some());
        let export: &[&[u8]] = &[b"--sh-syntax", b"--with-ulimit"];
        assert_eq!(session(export, None, None), Action::Done);
        assert_eq!(session(export, published, None), Action::Print);
        assert_eq!(
            session(&[b"--set-dbus"], published, published),
            Action::Done
        );
        assert_eq!(session(&[b"--set-dbus"], None, None), Action::Reject);
        let stale = publication(
            b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n",
            b"29\n",
        );
        assert_eq!(session(&[b"--set-dbus"], published, stale), Action::Reject);
        let remove: &[&[u8]] = &[b"--remove", b"DBUS_SESSION_BUS_ADDRESS"];
        assert_eq!(session(remove, None, None), Action::Done);
        assert_eq!(session(remove, published, None), Action::Reject);
        assert_eq!(session(&[b"--remove", b"HOME"], None, None), Action::Reject);
        assert_eq!(session(&[b"--unknown"], published, None), Action::Reject);
    }

    #[test]
    fn reject_untrusted_bus_output() {
        let export = b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n";
        for bad in [
            b"1\n".as_slice(),
            b"05\n",
            b"+17\n",
            b"17",
            b"77\n42\n",
            b"9999999999\n",
        ] {
            assert!(publication(export, bad).is_none());
        }
        for bad in [
            b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus;foo\n".as_slice(),
            b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\nHOME=xxx\n",
            b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus,guid=0\n",
            b"unix:path=/tmp/bus\n",
        ] {
            assert!(publication(bad, b"72\n").is_none());
        }
    }

    #[test]
    fn only_user_login_jobs_read_the_retail_profile() {
        for (user, name) in [
            (b"user".as_slice(), c"-sh"),
            (b"pulse", c"sh"),
            (b"root", c"sh"),
        ] {
            let login = parse_args(&[
                b"aegis-exec",
                b"-s",
                b"-u",
                user,
                b"-l",
                b"exec /usr/bin/clipboard",
            ])
            .unwrap();
            assert_eq!(login.shell_argv0(), Some(name));
            let direct =
                parse_args(&[b"aegis-exec", b"-s", b"-u", user, b"/usr/bin/clipboard"]).unwrap();
            assert_eq!(direct.shell_argv0(), None);
        }
        let bus = parse_args(&[
            b"aegis-exec",
            b"-u",
            b"user",
            b"-l",
            b"exec dbus-daemon --session --nofork --print-address=5 --print-pid=6",
        ])
        .unwrap();
        assert_eq!(bus.shell_argv0(), Some(c"-sh"));
    }

    #[test]
    fn retail_user_login_shell() {
        let args: &[&[u8]] = &[
            b"aegis-exec",
            b"-s",
            b"-u",
            b"user",
            b"-l",
            b"exec /usr/bin/mcompositor",
        ];
        assert_eq!(
            parse_args(args),
            Ok(Parsed {
                uid: 1000,
                gid: 1000,
                login_shell: true,
                cmd_index: 5,
            })
        );
    }

    #[test]
    fn retail_bare_command_and_pulse() {
        let dbus: &[&[u8]] = &[
            b"aegis-exec",
            b"-s",
            b"-u",
            b"user",
            b"dbus-send",
            b"--print-reply",
        ];
        assert_eq!(
            parse_args(dbus),
            Ok(Parsed {
                uid: 1000,
                gid: 1000,
                login_shell: false,
                cmd_index: 4,
            })
        );
        let pulse: &[&[u8]] = &[
            b"aegis-exec",
            b"-u",
            b"pulse",
            b"--",
            b"/usr/bin/pulseaudio",
        ];
        assert_eq!(
            parse_args(pulse),
            Ok(Parsed {
                uid: 1002,
                gid: 1002,
                login_shell: false,
                cmd_index: 4,
            })
        );
    }

    #[test]
    fn root_and_aegis_token_flag() {
        let args: &[&[u8]] = &[
            b"aegis-exec",
            b"-A",
            b"token",
            b"-u",
            b"root",
            b"/usr/sbin/ohmd",
        ];
        assert_eq!(
            parse_args(args),
            Ok(Parsed {
                uid: 0,
                gid: 0,
                login_shell: false,
                cmd_index: 5,
            })
        );
    }

    #[test]
    fn rejects_unknown_user_flags_and_traversal() {
        assert_eq!(
            parse_args(&[b"aegis-exec", b"-u", b"nobody", b"/bin/true"]),
            Err(3)
        );
        assert_eq!(parse_args(&[b"aegis-exec", b"-z", b"/bin/true"]), Err(4));
        assert_eq!(parse_args(&[b"aegis-exec", b"-u", b"user"]), Err(5));
        assert_eq!(parse_args(&[b"aegis-exec", b"-u"]), Err(2));
        assert_eq!(parse_args(&[b"aegis-exec", b"../evil"]), Err(6));
        assert_eq!(parse_args(&[]), Err(2));
    }
}

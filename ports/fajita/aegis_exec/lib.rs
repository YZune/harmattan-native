// SPDX-License-Identifier: GPL-2.0-or-later
//! Argument and user-mapping policy for the PR1.3 aegis-exec compatibility shim.
//! Retail Upstart jobs invoke aegis-exec with `-s`, `-u <user>`, `-l <shell-cmd>`,
//! or direct argv commands. Mainline Linux 7.3.9 lacks the Aegis LSM, so we drop
//! to the requested standard Unix UID/GID and execute the target command directly.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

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

    unsafe fn c_bytes<'a>(ptr: *const c_char) -> Option<&'a [u8]> {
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

    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn aegis_parse(
        argc: i32,
        argv: *const *const c_char,
        out_uid: &mut u32,
        out_gid: &mut u32,
        out_shell: &mut i32,
        out_index: &mut i32,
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
                *out_uid = parsed.uid;
                *out_gid = parsed.gid;
                *out_shell = i32::from(parsed.login_shell);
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
    fn retail_user_login_shell() {
        let args: &[&[u8]] = &[b"aegis-exec", b"-s", b"-u", b"user", b"-l", b"exec /usr/bin/mcompositor"];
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
        let dbus: &[&[u8]] = &[b"aegis-exec", b"-s", b"-u", b"user", b"dbus-send", b"--print-reply"];
        assert_eq!(
            parse_args(dbus),
            Ok(Parsed {
                uid: 1000,
                gid: 1000,
                login_shell: false,
                cmd_index: 4,
            })
        );
        let pulse: &[&[u8]] = &[b"aegis-exec", b"-u", b"pulse", b"--", b"/usr/bin/pulseaudio"];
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
        let args: &[&[u8]] = &[b"aegis-exec", b"-A", b"token", b"-u", b"root", b"/usr/sbin/ohmd"];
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
        assert_eq!(parse_args(&[b"aegis-exec", b"-u", b"nobody", b"/bin/true"]), Err(3));
        assert_eq!(parse_args(&[b"aegis-exec", b"-z", b"/bin/true"]), Err(4));
        assert_eq!(parse_args(&[b"aegis-exec", b"-u", b"user"]), Err(5));
        assert_eq!(parse_args(&[b"aegis-exec", b"-u"]), Err(2));
        assert_eq!(parse_args(&[b"aegis-exec", b"../evil"]), Err(6));
        assert_eq!(parse_args(&[]), Err(2));
    }
}

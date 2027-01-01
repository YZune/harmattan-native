// SPDX-License-Identifier: GPL-2.0-or-later
//! PR1.3's dbus.postinst deliberately relies on Aegis instead of setuid.
//! Forward SystemInfo and, on live overlays, EAP to the user session.
//! A long-lived association must not block another SystemInfo request.
//! The system bus still resolves names and owns activation and delivery.
use super::{USER_GID, USER_UID};
use core::ffi::CStr;

const BUS: (u32, u32) = (30007, 30015);
const USER: (u32, u32) = (USER_UID, USER_GID);
const INFO: &[u8] = b"com.nokia.SystemInfo";
const EAP: &[u8] = b"com.nokia.eap";
const EAP_SCRIPT: &[u8] = b"#!/bin/sh\nif [ -f /tmp/session_bus_address.user ]; then\n    source /tmp/session_bus_address.user\nfi\neapd.real\n";
const EAP_FILE: &[u8] = b"# WLAN security application D-Bus activation file\n[D-BUS Service]\nName=com.nokia.eap\nExec=/usr/bin/eapd\nUser=root\n";
const EXEC: &CStr = c"/usr/bin/sysinfo_service";
const SESSION: &[u8] = b"exec dbus-daemon --session --nofork --print-address=5 --print-pid=6";

// Do not give a shell or a sourced file any network privileges. Accept
// only the retail wrapper and reproduce its single environment export.
fn eap_env<'a>(script: &[u8], export: &'a [u8], pid: &[u8]) -> Option<&'a [u8]> {
    if !cfg!(daily) || script != EAP_SCRIPT {
        return None;
    }
    crate::publication(export, pid)?;
    export.strip_prefix(b"export ")?.strip_suffix(b"\n")
}

pub(super) fn session_command(job: Option<&[u8]>, args: &[&[u8]]) -> bool {
    job == Some(b"xsession/dbus")
        && args
            == [
                b"/usr/bin/aegis-exec".as_slice(),
                b"-u",
                b"user",
                b"-l",
                SESSION,
            ]
}

#[derive(Debug, PartialEq, Eq)]
enum Route {
    Reject,
    Retail,
    Session,
}

fn route(args: &[&[u8]], ids: (u32, u32)) -> Route {
    let [b"/usr/bin/aegis-dbus-launch", name] = args else {
        return Route::Reject;
    };
    if ids != BUS
        || !name.contains(&b'.')
        || name.len() > 255
        || name
            .iter()
            .any(|c| !(c.is_ascii_alphanumeric() || b"._-".contains(c)))
    {
        return Route::Reject;
    }
    if *name == INFO || (cfg!(daily) && *name == EAP) {
        Route::Session
    } else {
        Route::Retail
    }
}

// Recheck the locked, root-owned declaration at use time. Commands with
// arguments, quoting, alternate users or trailing keys are not this grant.
fn program(name: &[u8], declaration: &[u8]) -> Option<&'static CStr> {
    if name != INFO {
        return (cfg!(daily) && name == EAP && declaration == EAP_FILE).then_some(c"/usr/bin/eapd");
    }
    let exec = declaration
        .strip_prefix(b"[D-BUS Service]\nName=")?
        .strip_prefix(INFO)?
        .strip_prefix(b"\nExec=")?
        .strip_suffix(b"\nUser=root\n")?;
    (exec == EXEC.to_bytes()).then_some(EXEC)
}

#[derive(Clone, Copy)]
struct Peer {
    pid: i32,
    ids: (u32, u32),
}

impl Peer {
    fn listener(self, published: i32) -> bool {
        self.pid > 1 && self.pid == published && self.ids == USER
    }
    fn requester(self, packet: &[u8], name: &[u8]) -> bool {
        self.pid > 1
            && self.ids == BUS
            && packet == name
            && (name == INFO || cfg!(daily) && name == EAP)
    }
}

#[cfg(not(test))]
mod ffi {
    use super::*;
    use crate::ffi::{aegis_read, c_bytes};
    use core::ffi::c_char;
    use core::ptr::{null, null_mut};

    unsafe extern "C" {
        fn aegis_keep(enable: i32) -> i32;
        fn aegis_limit(mask: u32) -> i32;
        fn aegis_raise(bit: u32) -> i32;
        fn getuid() -> u32;
        fn getgid() -> u32;
        fn geteuid() -> u32;
        fn getegid() -> u32;
        fn getgroups(size: i32, list: *mut u32) -> i32;
        fn getpid() -> i32;
        fn getppid() -> i32;
        fn close(fd: i32) -> i32;
        fn fork() -> i32;
        fn _exit(code: i32) -> !;
        fn execv(path: *const c_char, args: *const *const c_char) -> i32;
        fn execve(
            path: *const c_char,
            args: *const *const c_char,
            env: *const *const c_char,
        ) -> i32;
        fn aegis_socket(pid: i32, server: i32, eap: i32) -> i32;
        fn aegis_peer(fd: i32, uid: &mut u32, gid: &mut u32) -> i32;
        fn aegis_receive(fd: i32, buf: *mut u8, size: usize, timeout: i32) -> i32;
        fn aegis_send(fd: i32, buf: *const u8, size: usize) -> i32;
        fn aegis_confine(keep: i32) -> i32;
        fn aegis_wait(pid: i32) -> i32;
    }

    fn identity() -> Option<(u32, u32)> {
        let ids = unsafe { (getuid(), getgid()) };
        (ids == unsafe { (geteuid(), getegid()) }).then_some(ids)
    }

    fn read<'a>(path: &CStr, buffer: &'a mut [u8]) -> Option<&'a [u8]> {
        let n = unsafe { aegis_read(path.as_ptr(), buffer.as_mut_ptr(), buffer.len()) };
        buffer.get(..n as usize)
    }

    struct Socket(i32);
    impl Drop for Socket {
        fn drop(&mut self) {
            unsafe { close(self.0) };
        }
    }
    impl Socket {
        fn open(owner: i32, server: bool, name: &[u8]) -> Option<Self> {
            let fd = unsafe { aegis_socket(owner, i32::from(server), i32::from(name == EAP)) };
            (fd >= 0).then(|| Self(fd))
        }

        fn peer(&self) -> Peer {
            let (mut uid, mut gid) = (0, 0);
            let pid = unsafe { aegis_peer(self.0, &mut uid, &mut gid) };
            Peer {
                pid,
                ids: (uid, gid),
            }
        }

        fn send(&self, bytes: &[u8]) -> bool {
            unsafe { aegis_send(self.0, bytes.as_ptr(), bytes.len()) == bytes.len() as i32 }
        }

        fn recv<'a>(&self, bytes: &'a mut [u8], ms: i32) -> Option<&'a [u8]> {
            let n = unsafe { aegis_receive(self.0, bytes.as_mut_ptr(), bytes.len(), ms) };
            bytes.get(..n as usize)
        }
    }

    const FAILED: i32 = 126;
    // EAPOL uses AF_PACKET. The retail key installation uses nl80211.
    const NETWORK: [u32; 2] = [12, 13]; // CAP_NET_ADMIN, CAP_NET_RAW

    #[unsafe(no_mangle)]
    pub extern "C" fn aegis_prepare_relay() -> i32 {
        if !cfg!(daily) {
            return 0;
        }
        if identity() != Some((0, 0)) || unsafe { getppid() != 1 } {
            return FAILED;
        }
        unsafe { aegis_keep(1) }
    }
    fn submit(name: &[u8]) -> Option<i32> {
        let mut number = [0; 16];
        let pid = crate::session_pid(read(c"/tmp/dbus-info-pid", &mut number)?)?;
        let socket = Socket::open(pid, false, name)?;
        if !socket.peer().listener(pid) || !socket.send(name) {
            return None;
        }
        // Like an exec'd retail helper, this one D-Bus child lives for
        // its service. Neither daemon nor any unrelated request waits.
        let mut response = [0u8; 1];
        let [code] = socket.recv(&mut response, -1)? else {
            return None;
        };
        Some(i32::from(*code))
    }

    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn aegis_activate(argc: i32, argv: *const *const c_char) -> i32 {
        if argc != 2 || argv.is_null() {
            return FAILED;
        }
        // SAFETY: main supplied exactly two NUL-terminated arguments.
        let Some((path, name)) = (unsafe { c_bytes(*argv).zip(c_bytes(*argv.add(1))) }) else {
            return FAILED;
        };
        match route(&[path, name], identity().unwrap_or_default()) {
            Route::Reject => FAILED,
            Route::Retail => {
                let original = c"/usr/lib/dbus-1.0/dbus-daemon-launch-helper".as_ptr();
                let args = [original, unsafe { *argv.add(1) }, null()];
                unsafe { execv(original, args.as_ptr()) };
                FAILED
            }
            Route::Session => submit(name).unwrap_or(FAILED),
        }
    }

    // The parent may have died before PR_SET_PDEATHSIG took effect.
    fn confine(owner: i32, keep: i32) {
        if unsafe { aegis_confine(keep) != 0 || getppid() != owner } {
            unsafe { _exit(FAILED) }
        }
    }

    fn run(client: &Socket, name: &[u8]) -> Option<u8> {
        let peer = client.peer();
        if !peer.requester(
            client.recv(&mut [0u8; INFO.len()][..name.len()], 1000)?,
            name,
        ) {
            return None;
        }
        let mut file = [0; 128];
        let path = if cfg!(daily) && name == EAP {
            c"/usr/share/dbus-1/system-services/com.nokia.eap.service"
        } else {
            c"/usr/share/dbus-1/system-services/com.nokia.SystemInfo.service"
        };
        let mut exe = program(name, read(path, &mut file)?)?;
        let mut address = [0u8; 160];
        let mut session = null();
        if name == EAP {
            let mut script = [0; 128];
            let mut export = [0; 160];
            let mut pid = [0; 16];
            let value = eap_env(
                read(exe, &mut script)?,
                read(c"/tmp/session_bus_address.user", &mut export)?,
                read(c"/tmp/dbus-info-pid", &mut pid)?,
            )?;
            address.get_mut(..value.len())?.copy_from_slice(value);
            session = address.as_ptr().cast();
            exe = c"/usr/bin/eapd.real";
        }
        let owner = unsafe { getpid() };
        match unsafe { fork() } {
            0 => {
                confine(owner, -1);
                if name == EAP && NETWORK.iter().any(|&bit| unsafe { aegis_raise(bit) != 0 }) {
                    unsafe { _exit(FAILED) }
                }
                let args = [exe.as_ptr(), null()];
                let env = [
                    c"DBUS_STARTER_BUS_TYPE=system".as_ptr(),
                    c"DBUS_STARTER_ADDRESS=unix:path=/var/run/dbus/system_bus_socket".as_ptr(),
                    c"DBUS_SYSTEM_BUS_ADDRESS=unix:path=/var/run/dbus/system_bus_socket".as_ptr(),
                    c"HOME=/home/user".as_ptr(),
                    c"PATH=/usr/bin:/bin".as_ptr(),
                    session,
                    null(),
                ];
                unsafe {
                    execve(exe.as_ptr(), args.as_ptr(), env.as_ptr());
                    _exit(FAILED)
                }
            }
            child if child > 1 => u8::try_from(unsafe { aegis_wait(child) }).ok(),
            _ => None,
        }
    }

    // Only the original login-shell exec path reaches this point, after
    // setgroups/setgid/setuid. The parent execs the session bus as before.
    #[unsafe(no_mangle)]
    pub extern "C" fn aegis_relay() -> i32 {
        if identity() != Some(USER) || unsafe { getppid() != 1 || getgroups(0, null_mut()) != 0 } {
            return FAILED;
        }
        if cfg!(daily) {
            let mask = NETWORK.iter().fold(0, |mask, bit| mask | (1 << bit));
            // Narrow immediately after setuid. The session daemon and
            // SystemInfo inherit no permitted or inheritable capabilities.
            if unsafe { aegis_limit(mask) != 0 || aegis_keep(0) != 0 } {
                return FAILED;
            }
            let result = listen(EAP);
            if unsafe { aegis_limit(0) } != 0 || result != 0 {
                return FAILED;
            }
        }
        listen(INFO)
    }

    fn listen(name: &'static [u8]) -> i32 {
        let owner = unsafe { getpid() };
        let Some(listener) = Socket::open(owner, true, name) else {
            return FAILED;
        };
        match unsafe { fork() } {
            0 => {
                confine(owner, listener.0);
                loop {
                    // aegis_confine preserved only the listener as fd 3.
                    let fd = unsafe { aegis_receive(3, null_mut(), 0, -1) };
                    if fd < 0 {
                        unsafe { _exit(FAILED) }
                    }
                    let client = Socket(fd);
                    if let Some(code) = run(&client, name) {
                        client.send(&[code]);
                    }
                }
            }
            child if child > 1 => 0,
            _ => FAILED,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_session_daemon_has_a_receiver() {
        let job = Some(b"xsession/dbus".as_slice());
        let mut args: [&[u8]; 5] = [b"/usr/bin/aegis-exec", b"-u", b"user", b"-l", SESSION];
        assert!(session_command(job, &args));
        assert!(!session_command(None, &args));
        assert!(!session_command(Some(b"dbus"), &args));
        for (idx, replacement) in [
            (0, b"aegis-exec".as_slice()),
            (2, b"root"),
            (3, b"-s"),
            (4, b"exec dbus-daemon --session --nofork"),
            (
                4,
                b"exec dbus-daemon --session --nofork --print-address=5 --print-pid=6; exit",
            ),
        ] {
            let old = args[idx];
            args[idx] = replacement;
            assert!(!session_command(job, &args));
            args[idx] = old;
        }
    }

    #[test]
    fn only_live_overlays_dispatch_the_original_eap_wrapper() {
        let export = b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n";
        let pid = b"35\n";
        assert_eq!(
            eap_env(EAP_SCRIPT, export, pid),
            cfg!(daily).then_some(b"DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus".as_slice())
        );
        assert!(eap_env(&EAP_SCRIPT[1..], export, pid).is_none());
        assert!(eap_env(EAP_SCRIPT, export, b"0\n").is_none());
        assert!(
            eap_env(
                EAP_SCRIPT,
                b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\nextra\n",
                pid
            )
            .is_none()
        );
        let helper = b"/usr/bin/aegis-dbus-launch";
        let bus = Peer { pid: 19, ids: BUS };
        assert_eq!(
            route(&[helper, EAP], BUS),
            if cfg!(daily) {
                Route::Session
            } else {
                Route::Retail
            }
        );
        assert_eq!(
            program(EAP, EAP_FILE),
            cfg!(daily).then_some(c"/usr/bin/eapd")
        );
        assert_eq!(bus.requester(EAP, EAP), cfg!(daily));
        assert!(!bus.requester(EAP, INFO));
        assert!(!bus.requester(INFO, EAP));
        assert!(!Peer { pid: 19, ids: USER }.requester(EAP, EAP));
        assert_eq!(route(&[helper, EAP], USER), Route::Reject);
        assert!(program(INFO, EAP_FILE).is_none());
        assert!(program(EAP, &EAP_FILE[1..]).is_none());
        assert!(program(b"com.nokia.eap2", EAP_FILE).is_none());
    }

    #[test]
    fn only_the_bus_can_request_session_activation() {
        let helper = b"/usr/bin/aegis-dbus-launch";
        assert_eq!(route(&[helper, INFO], BUS), Route::Session);
        for name in [
            b"org.gnome.GConf".as_slice(),
            b"com.nokia.SystemInfo2",
            b"com.new.Package",
        ] {
            assert_eq!(route(&[helper, name], BUS), Route::Retail);
        }
        for ids in [USER, (0, 0), (BUS.0, USER.1), (BUS.1, BUS.0)] {
            assert_eq!(route(&[helper, INFO], ids), Route::Reject);
            assert!(!Peer { pid: 9, ids }.requester(INFO, INFO));
        }
        for bad in [
            &[helper.as_slice()][..],
            &[helper, INFO, b"arg"],
            &[b"/wrong", INFO],
            &[helper, b"com.nokia.SystemInfo arg"],
            &[helper, b"../bin/true"],
        ] {
            assert_eq!(route(bad, BUS), Route::Reject);
        }
        let bus = Peer { pid: 9, ids: BUS };
        assert!(bus.requester(INFO, INFO));
        assert!(!bus.requester(b"com.nokia.SystemInfo\0", INFO));
        assert!(!bus.requester(b"com.nokia.SystemInfo2", INFO));
        assert!(!Peer { pid: 0, ids: BUS }.requester(INFO, INFO));
        assert!(!bus.listener(9));
        let user = Peer { pid: 9, ids: USER };
        assert!(user.listener(9));
        assert!(!user.listener(10));
        assert!(!Peer { pid: 1, ids: USER }.listener(1));
    }

    #[test]
    fn declaration_cannot_supply_another_user_command_or_arguments() {
        let original = "[D-BUS Service]\nName=com.nokia.SystemInfo\nExec=/usr/bin/sysinfo_service\nUser=root\n";
        assert_eq!(program(INFO, original.as_bytes()), Some(EXEC));
        for bad in [
            original.replace("root", "user"),
            original.replace("Exec=", "Exec=/bin/sh "),
            original.replace("SystemInfo", "SystemInfo2"),
            original.replace("service\n", "service -u\n"),
            original.replace("/usr/", "/usr/../usr/"),
            format!("{original}User=user\n"),
            original.replace("service\n", "service\0\n"),
        ] {
            assert_eq!(program(INFO, bad.as_bytes()), None);
        }
    }
}

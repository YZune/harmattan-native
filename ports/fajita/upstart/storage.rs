// SPDX-License-Identifier: GPL-2.0-or-later
//! PR1.3 user volumes. Never persist the root upper, jobs, device nodes,
//! /run or /var/run. The board publishes these mounts before cloning init.
#[unsafe(no_mangle)]
extern "C" fn store_allowed(cp: u32, sb: u32, encryption: u32, space: u64) -> i32 {
    // Block-protected F2FS mount already rejected pending fsync recovery.
    i32::from(cp != 0 && cp & !0x5c5 == 0 && sb == 0 && encryption == 0 && space >= 512 << 20)
}

// Only a failed, block-protected mount reporting the need for write access
// may enter recovery. Leave the final protected mount to the normal checks.
#[cfg(any(test, storage_recover))]
fn recover(
    blocked: bool,
    mut mount: impl FnMut(bool) -> bool,
    sync: impl FnOnce() -> bool,
    unmount: impl FnOnce() -> bool,
) -> bool {
    if !blocked || !mount(false) {
        return false;
    }
    let synced = sync();
    unmount() && synced && mount(true)
}

#[cfg(storage_recover)]
#[unsafe(no_mangle)]
unsafe extern "C" fn store_recover(pin: *const core::ffi::c_char, blocked: i32) -> i32 {
    unsafe extern "C" {
        fn store_recovery_mount(pin: *const core::ffi::c_char, readonly: i32) -> i32;
        fn store_recovery_sync() -> i32;
        fn store_recovery_unmount() -> i32;
    }
    // The caller owns this checked volume pin for all synchronous calls.
    i32::from(recover(
        blocked == 1,
        |readonly| unsafe { store_recovery_mount(pin, readonly.into()) == 1 },
        || unsafe { store_recovery_sync() == 1 },
        || unsafe { store_recovery_unmount() == 1 },
    ))
}

// The standalone image is also used for a RAM trial. During the trial
// boot_a contains the verified previous tag. Never expose the data volume
// before this exact candidate is installed. Reject unknown boot formats.
#[cfg(any(storage_resident, test))]
#[unsafe(no_mangle)]
extern "C" fn store_installed(header: &[u8; 64], candidate: &[u8; 16]) -> i32 {
    let valid = |tag: &[u8]| {
        tag.starts_with(b"HT6")
            && tag[3..13]
                .iter()
                .all(|c| c.is_ascii_digit() || matches!(c, b'A'..=b'F'))
            && tag[13..] == [0; 3]
    };
    let installed = &header[48..];
    if &header[..8] != b"ANDROID!"
        || header[36..40] != 4096_u32.to_le_bytes()
        || header[40..44] != [0; 4]
        || !valid(candidate)
        || (installed != [0; 16] && !valid(installed))
    {
        return -1;
    }
    i32::from(installed == candidate)
}

// A restored session can emit a short cue before the welcome movie.
// Muted probes keep that cue off the speaker. Release on XImage preroll
// (before playback) or player exit, even when the movie fails.
#[cfg(any(test, not(storage_resident)))]
#[unsafe(no_mangle)]
extern "C" fn store_wait_for_preroll(preroll: i32, exited: i32) -> i32 {
    i32::from(preroll == 0 && exited == 0)
}

fn scope(name: &[u8], resident: bool) -> bool {
    if resident {
        name == b"pr13-v1"
    } else {
        name.len() == 38
            && name.starts_with(b"probe-")
            && name[6..]
                .iter()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
    }
}

#[derive(Debug, PartialEq, Eq)]
enum Action {
    Create,
    Restore,
    Discard,
}

fn action(resident: bool, write: bool, clean: bool, exists: bool) -> Option<Action> {
    match (resident, write, clean, exists) {
        (true, false, false, false) | (false, true, false, false) => Some(Action::Create),
        (_, false, false, true) => Some(Action::Restore),
        (false, false, true, true) => Some(Action::Discard),
        _ => None,
    }
}

const MOUNTS: &[(&core::ffi::CStr, &core::ffi::CStr)] = &[
    (c"/home", c"/proc/1/root/home"),
    (c"/home/user/MyDocs", c"/proc/1/root/home/user/MyDocs"),
    (
        c"/run/pr13/merged/etc/osso-af-init/gconf-dir",
        c"/proc/1/root/etc/osso-af-init/gconf-dir",
    ),
    (c"/run/pr13/merged/var/lib/mce", c"/proc/1/root/var/lib/mce"),
    (
        c"/run/pr13/merged/var/lib/bluetooth",
        c"/proc/1/root/var/lib/bluetooth",
    ),
    (
        c"/run/pr13/merged/var/cache/timed",
        c"/proc/1/root/var/cache/timed",
    ),
    (
        c"/run/pr13/merged/var/opt/rovio/angrybirdsfreemagic",
        c"/proc/1/root/var/opt/rovio/angrybirdsfreemagic",
    ),
];

// The outer PID 1 has reaped the worker that requested the retail shutdown.
// Release the guest namespace before the board's last F2FS references.
// A failed unmount must not strand unrelated bindings.
fn finish(
    retire: impl FnOnce() -> bool,
    sync: impl FnOnce() -> bool,
    mut unmount: impl FnMut(&core::ffi::CStr) -> bool,
) -> bool {
    let mut ok = retire();
    ok &= sync();
    for (path, _) in MOUNTS.iter().rev() {
        ok &= unmount(path);
    }
    ok
}

#[cfg(not(test))]
#[unsafe(no_mangle)]
extern "C" fn store_finish(guest: i32) -> i32 {
    unsafe extern "C" {
        fn store_retire_child(pid: i32) -> i32;
        fn store_sync_home() -> i32;
        fn umount(path: *const core::ffi::c_char) -> i32;
    }
    // Only the direct child created with CLONE_NEWPID and constant board
    // paths are accepted. No guest-supplied pid, descriptor or pathname.
    i32::from(finish(
        || guest > 1 && unsafe { store_retire_child(guest) == 1 },
        || unsafe { store_sync_home() == 1 },
        |path| unsafe { umount(path.as_ptr()) == 0 },
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shutdown_drains_writers_then_unmounts_nested_media_before_home() {
        use std::cell::Cell;
        for failed in [None, Some(c"/home/user/MyDocs"), Some(c"/home")] {
            let phase = Cell::new(0);
            let mut paths = Vec::new();
            let result = finish(
                || {
                    phase.set(1);
                    true
                },
                || {
                    assert_eq!(phase.replace(2), 1);
                    true
                },
                |path| {
                    assert_eq!(phase.get(), 2);
                    paths.push(path.to_owned());
                    Some(path) != failed
                },
            );
            assert_eq!(result, failed.is_none());
            assert_eq!(paths.len(), 7);
            assert_eq!(paths[5].as_c_str(), c"/home/user/MyDocs");
            assert_eq!(paths[6].as_c_str(), c"/home");
        }
    }

    #[test]
    fn recovery_never_retries_or_exposes_a_writable_mount_to_the_guest() {
        use std::cell::RefCell;
        for (fail, expected) in [
            (0, ""),
            (1, "w"),
            (2, "wsu"),
            (3, "wsu"),
            (4, "wsur"),
            (5, "wsur"),
        ] {
            let steps = RefCell::new(String::new());
            let record = |step, code| {
                steps.borrow_mut().push(step);
                fail != code
            };
            let ok = recover(
                fail != 0,
                |ro| if ro { record('r', 4) } else { record('w', 1) },
                || record('s', 2),
                || record('u', 3),
            );
            assert_eq!(ok, fail == 5);
            assert_eq!(steps.into_inner(), expected);
        }
    }

    #[test]
    fn a_restored_startup_cue_cannot_consume_the_movie_mute() {
        assert_eq!(store_wait_for_preroll(0, 0), 1);
        assert_eq!(store_wait_for_preroll(1, 0), 0);
        assert_eq!(store_wait_for_preroll(1, 1), 0);
        assert_eq!(store_wait_for_preroll(0, 1), 0);
    }

    #[test]
    fn only_the_exact_installed_candidate_may_attach() {
        let mut header = [0; 64];
        let candidate = b"HT6ABCD012345\0\0\0";
        header[..8].copy_from_slice(b"ANDROID!");
        header[36..40].copy_from_slice(&4096_u32.to_le_bytes());
        assert_eq!(store_installed(&header, candidate), 0);
        header[48..].copy_from_slice(b"HT6ABCD012346\0\0\0");
        assert_eq!(store_installed(&header, candidate), 0);
        header[48..].copy_from_slice(candidate);
        assert_eq!(store_installed(&header, candidate), 1);
        assert_eq!(store_installed(&header, &[0; 16]), -1);
        for byte in [0, 36, 40, 48, 63] {
            let mut bad = header;
            bad[byte] ^= 1;
            assert_eq!(store_installed(&bad, candidate), -1);
        }
    }

    #[test]
    fn only_normal_checkpoints_on_the_existing_volume() {
        let min = 512 << 20;
        assert_eq!(store_allowed(68, 0, 0, min), 1);
        for (cp, sb, encrypted, space) in [
            (0, 0, 0, min),
            (70, 0, 0, min),
            (68, 1, 0, min),
            (68, 0, 1, min),
            (68, 0, 0, min - 1),
        ] {
            assert_eq!(store_allowed(cp, sb, encrypted, space), 0);
        }
    }

    #[test]
    fn probe_cannot_claim_the_resident_profile() {
        let test = b"probe-0123456789abcdef0123456789abcdef";
        assert!(scope(test, false));
        assert!(!scope(test, true));
        assert!(scope(b"pr13-v1", true));
        for name in [
            b"pr13-v1".as_slice(),
            b".",
            b"MyDocs",
            b"probe-0123456789abcdef0123456789abcde/",
            b"probe-0123456789abcdef0123456789abcde",
            b"probe-0123456789abcdef0123456789abcdeF",
        ] {
            assert!(!scope(name, false));
        }
    }

    #[test]
    fn probes_never_reset_an_existing_profile() {
        use Action::*;
        assert_eq!(action(true, false, false, false), Some(Create));
        assert_eq!(action(true, false, false, true), Some(Restore));
        assert_eq!(action(true, false, true, true), None);
        assert_eq!(action(false, true, false, false), Some(Create));
        assert_eq!(action(false, true, false, true), None);
        assert_eq!(action(false, false, false, false), None);
        assert_eq!(action(false, false, false, true), Some(Restore));
        assert_eq!(action(false, false, true, false), None);
        assert_eq!(action(false, false, true, true), Some(Discard));
    }
}

#[cfg(not(test))]
mod volume {
    use super::*;
    use core::ffi::{CStr, c_char};

    const USER: u32 = 1000;
    const PRIVATE: u32 = 0o700;
    const MARKER: &CStr = c"format-v1";
    const STAGING: &CStr = c".pr13-initializing";
    type Result<T> = core::result::Result<T, ()>;

    unsafe extern "C" {
        fn store_open(dir: i32, name: *const c_char, uid: u32, mode: u32) -> i32;
        fn store_create(dir: i32, name: *const c_char, uid: u32, mode: u32) -> i32;
        fn store_file(dir: i32, name: *const c_char, uid: u32, create: i32) -> i32;
        fn store_source(name: *const c_char) -> i32;
        fn store_bind(fd: i32, dest: *const c_char) -> i32;
        fn store_same(outer: *const c_char, inner: *const c_char) -> i32;
        fn store_publish(dir: i32, from: *const c_char, to: *const c_char) -> i32;
        fn dup(fd: i32) -> i32;
        fn close(fd: i32) -> i32;
        fn fsync(fd: i32) -> i32;
        fn read(fd: i32, ptr: *mut u8, count: usize) -> isize;
        fn write(fd: i32, ptr: *const u8, count: usize) -> isize;
        fn mkdir(path: *const c_char, mode: u32) -> i32;
    }

    fn check(ok: bool) -> Result<()> {
        ok.then_some(()).ok_or(())
    }

    struct Fd(i32);
    impl Drop for Fd {
        fn drop(&mut self) {
            unsafe {
                close(self.0);
            }
        }
    }

    impl Fd {
        fn take(n: i32) -> Result<Self> {
            check(n >= 0)?;
            Ok(Self(n))
        }

        fn sync(&self) -> Result<()> {
            check(unsafe { fsync(self.0) } == 0)
        }

        fn dir(&self, name: &CStr, uid: u32, mode: u32, create: bool) -> Result<Self> {
            // Only create children inside an exclusively created staging tree.
            Self::take(unsafe {
                if create {
                    store_create(self.0, name.as_ptr(), uid, mode)
                } else {
                    store_open(self.0, name.as_ptr(), uid, mode)
                }
            })
        }

        fn user(&self, name: &CStr, create: bool) -> Result<Self> {
            self.dir(name, USER, PRIVATE, create)
        }

        fn bind(&self, dest: &CStr) -> Result<()> {
            check(unsafe { store_bind(self.0, dest.as_ptr()) } == 1)
        }

        fn file(&self, name: &CStr, uid: u32, create: bool) -> Result<Self> {
            Self::take(unsafe { store_file(self.0, name.as_ptr(), uid, create.into()) })
        }

        fn put(&self, bytes: &[u8]) -> Result<()> {
            check(unsafe { write(self.0, bytes.as_ptr(), bytes.len()) } == bytes.len() as isize)
        }

        fn sample(&self, name: &CStr, uid: u32, value: &[u8], create: bool) -> Result<()> {
            let file = self.file(name, uid, create)?;
            if create {
                file.put(value)?;
                file.sync()?;
                self.sync()?;
            }
            let mut buf = [0; 65];
            let file = self.file(name, uid, false)?;
            let n = unsafe { read(file.0, buf.as_mut_ptr(), buf.len()) };
            check(n == value.len() as isize && buf.get(..value.len()) == Some(value))
        }

        fn seed(&self, name: &CStr, source: &CStr, expected: usize) -> Result<()> {
            let from = Self::take(unsafe { store_source(source.as_ptr()) })?;
            let to = self.file(name, USER, true)?;
            let mut buf = [0; 16384];
            let mut len = 0;
            loop {
                let n = unsafe { read(from.0, buf.as_mut_ptr(), buf.len()) };
                if n == 0 {
                    break;
                }
                let part = buf.get(..n as usize).ok_or(())?;
                to.put(part)?;
                len += part.len();
            }
            check(len == expected)?;
            to.sync()?;
            self.sync()
        }
    }

    // Same writable paths as retail. Only the initial Calendar DB and the
    // two XML defaults have content in the authenticated source filesystem.
    fn profile(root: &Fd, media: &Fd, create: bool, bind: bool, token: &CStr) -> Result<()> {
        let home = root.dir(c"home", 0, 0o755, create)?;
        let user = home.user(c"user", create)?;
        // The media bind target must still be a private directory. The
        // user owns the other home subdirectories and can delete caches.
        user.user(c"MyDocs", create)?;
        let gconf = root.user(c"gconf", create)?;
        let timed = root.user(c"timed", create)?;
        let radio = root.user(c"mce", create)?;
        let bluetooth = root.user(c"bluetooth", create)?;
        let game = root.user(c"rovio", create)?;
        if create {
            for name in [c".gconf", c".cache", c".wallpapers", c".config"] {
                user.user(name, true)?;
            }
            user.user(c".local", true)?
                .user(c"share", true)?
                .user(c"applications", true)?;
            timed.user(c"aegis", true)?;
            user.user(c".calendar", true)?.seed(
                c"db",
                c"/run/pr13/lower/etc/skel/.calendar/db",
                2315264,
            )?;
            let touch = gconf.user(c"meegotouch", true)?;
            touch.seed(
                c"%gconf.xml",
                c"/run/pr13/lower/etc/osso-af-init/gconf-dir/meegotouch/%gconf.xml",
                0,
            )?;
            touch.user(c"theme", true)?.seed(
                c"%gconf.xml",
                c"/run/pr13/lower/etc/osso-af-init/gconf-dir/meegotouch/theme/%gconf.xml",
                139,
            )?;
        }
        let docs = if cfg!(storage_resident) {
            Fd::take(unsafe { dup(media.0) })?
        } else {
            let config = user.user(c".config", false)?;
            let docs = root.user(c"MyDocs", create)?;
            for name in [c"Pictures", c"Music", c".wallpapers"] {
                docs.user(name, create)?;
            }
            // Both boots compare exactly the same bytes. Never create a
            // missing file on read, or expose the owner's media to a probe.
            for dir in [&config, &docs, &game] {
                dir.sample(c".data-probe", USER, token.to_bytes(), create)?;
            }
            docs
        };
        if bind {
            home.bind(c"/home")?;
            docs.bind(c"/home/user/MyDocs")?;
            gconf.bind(c"/run/pr13/merged/etc/osso-af-init/gconf-dir")?;
            radio.bind(c"/run/pr13/merged/var/lib/mce")?;
            bluetooth.bind(c"/run/pr13/merged/var/lib/bluetooth")?;
            game.bind(c"/run/pr13/merged/var/opt/rovio/angrybirdsfreemagic")?;
            let target = c"/run/pr13/merged/var/cache/timed";
            check(unsafe { mkdir(target.as_ptr(), 0o755) } == 0)?;
            timed.bind(target)?;
        }
        Ok(())
    }

    #[cfg(storage_clean)]
    mod cleanup {
        use super::*;
        use core::ffi::c_void;
        unsafe extern "C" {
            fn store_entries(fd: i32) -> *mut c_void;
            fn store_next(dir: *mut c_void, name: *mut c_char) -> i32;
            fn store_subdir(parent: i32, name: *const c_char) -> i32;
            fn store_remove(parent: i32, name: *const c_char, directory: i32) -> i32;
            fn closedir(dir: *mut c_void) -> i32;
        }
        struct Entries(*mut c_void);
        impl Drop for Entries {
            fn drop(&mut self) {
                unsafe {
                    closedir(self.0);
                }
            }
        }

        fn remove(parent: &Fd, name: &CStr, directory: bool) -> Result<()> {
            check(unsafe { store_remove(parent.0, name.as_ptr(), directory.into()) } == 0)
        }

        // Runs on a fresh offline boot, before any process can open this
        // tree. Do not follow links, and leave the scope marker until last.
        fn clear(parent: &Fd, depth: u32, budget: &mut u32) -> Result<()> {
            check(depth < 48)?;
            let dir = Entries(unsafe { store_entries(parent.0) });
            check(!dir.0.is_null())?;
            let mut bytes = [0u8; 256];
            loop {
                match unsafe { store_next(dir.0, bytes.as_mut_ptr().cast()) } {
                    0 => return Ok(()),
                    1 => (),
                    _ => return Err(()),
                }
                let name = CStr::from_bytes_until_nul(&bytes).map_err(|_| ())?;
                if name == c"." || name == c".." || (depth == 0 && name == MARKER) {
                    continue;
                }
                *budget = budget.checked_sub(1).ok_or(())?;
                let fd = unsafe { store_subdir(parent.0, name.as_ptr()) };
                if fd != -2 {
                    clear(&Fd::take(fd)?, depth + 1, budget)?;
                }
                remove(parent, name, fd != -2)?;
            }
        }

        pub(super) fn discard(base: &Fd, name: &CStr, root: &Fd) -> Result<()> {
            check(scope(name.to_bytes(), false))?;
            clear(root, 0, &mut 100_000)?;
            remove(root, MARKER, false)?;
            remove(base, name, true)?;
            base.sync()?;
            check(unsafe { store_open(base.0, name.as_ptr(), 0, PRIVATE) } == -2)
        }
    }

    fn attach(base: Fd, docs: Fd, name: &CStr, pin: &[u8], writable: bool) -> Result<i32> {
        check(scope(name.to_bytes(), cfg!(storage_resident)) && pin.len() == 64)?;
        let fd = unsafe { store_open(base.0, name.as_ptr(), 0, PRIVATE) };
        let decision = action(
            cfg!(storage_resident),
            cfg!(storage_write),
            cfg!(storage_clean),
            fd != -2,
        );
        if fd == -2 {
            check(decision == Some(Action::Create))?;
            if !writable {
                return Ok(0);
            }
            // A probe owns only its unique directory. Mark it first so a
            // failed seed can be discarded by the matching cleanup boot.
            let staging = if cfg!(storage_resident) {
                STAGING
            } else {
                name
            };
            let root = base.dir(staging, 0, PRIVATE, true)?;
            root.sample(MARKER, 0, pin, true)?;
            base.sync()?;
            profile(&root, &docs, true, false, name)?;
            if cfg!(storage_resident) {
                check(unsafe { store_publish(base.0, staging.as_ptr(), name.as_ptr()) } == 0)?;
            }
            base.sync()?;
            profile(&root, &docs, false, true, name)?;
            Ok(2)
        } else {
            let root = Fd::take(fd)?;
            let decision = decision.ok_or(())?;
            root.sample(MARKER, 0, pin, false)?;
            #[cfg(storage_clean)]
            {
                check(decision == Action::Discard)?;
                if writable {
                    cleanup::discard(&base, name, &root)?;
                }
                Ok(0)
            }
            #[cfg(not(storage_clean))]
            {
                check(decision == Action::Restore)?;
                profile(&root, &docs, false, writable, name)?;
                Ok(1)
            }
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn store_attach(
        base: i32,
        docs: i32,
        name: *const c_char,
        pin: *const c_char,
        writable: i32,
    ) -> i32 {
        // C owns the borrowed descriptors and both validated C strings.
        let duplicate = |fd| Fd::take(unsafe { dup(fd) });
        let result = (|| {
            attach(
                duplicate(base)?,
                duplicate(docs)?,
                unsafe { CStr::from_ptr(name) },
                unsafe { CStr::from_ptr(pin) }.to_bytes(),
                writable != 0,
            )
        })();
        result.unwrap_or(-1)
    }

    #[unsafe(no_mangle)]
    extern "C" fn store_guest() -> i32 {
        i32::from(
            MOUNTS
                .iter()
                .all(|(a, b)| unsafe { store_same(a.as_ptr(), b.as_ptr()) } == 1),
        )
    }
}

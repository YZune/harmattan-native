// SPDX-License-Identifier: GPL-2.0-or-later
//! EGL images belong to the display. A texture name is resolved in its
//! source context once. Closing that group does not release the image.
#![forbid(unsafe_code)]

use super::{ContextId, Kind, Store};
use core::{ffi::c_void, ptr::NonNull};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    BadContext,
    BadParameter,
    Allocation,
    Native(u32),
}

// Only Mesa can interpret this pointer. The client receives a nonzero token,
// independent of both the allocation address and the reusable array slot.
pub type Image = NonNull<c_void>;

struct Entry {
    token: u32,
    native: Image,
}

pub(super) struct Images {
    entries: [Option<Entry>; 63],
    issued: u32,
}

impl Images {
    pub(super) fn new() -> Self {
        Self {
            entries: [const { None }; 63],
            issued: 0,
        }
    }

    fn index(&self, token: u32) -> Option<usize> {
        if token == 0 {
            return None;
        }
        self.entries
            .iter()
            .position(|slot| slot.as_ref().is_some_and(|e| e.token == token))
    }
}

impl Store {
    pub fn create_image(
        &mut self,
        source: ContextId,
        texture: u32,
        level: u32,
        preserve: u32,
        create: impl FnOnce(u32) -> Result<Image, Error>,
    ) -> Result<u32, Error> {
        // A missing name and a missing context have different EGL errors.
        let real =
            self.real(source, Kind::Texture, texture)
                .ok_or_else(|| match self.locate(source) {
                    Ok(_) => Error::BadParameter,
                    Err(_) => Error::BadContext,
                })?;
        if level > 31 || preserve > 1 {
            return Err(Error::BadParameter);
        }
        let token = self.images.issued.checked_add(1).ok_or(Error::Allocation)?;
        let slot = self
            .images
            .entries
            .iter_mut()
            .find(|slot| slot.is_none())
            .ok_or(Error::Allocation)?;
        // Check capacity before calling Mesa. A failed creation consumes
        // neither a token nor a slot.
        let native = create(real)?;
        *slot = Some(Entry { token, native });
        self.images.issued = token;
        Ok(token)
    }

    pub fn image(&self, token: u32) -> Option<Image> {
        let i = self.images.index(token)?;
        Some(self.images.entries[i].as_ref()?.native)
    }

    pub fn destroy_image(&mut self, token: u32, release: impl FnOnce(Image) -> bool) -> bool {
        let Some(i) = self.images.index(token) else {
            return false;
        };
        let slot = &mut self.images.entries[i];
        if !slot.as_ref().is_some_and(|entry| release(entry.native)) {
            return false;
        }
        *slot = None;
        true
    }

    /// Revoke all public tokens on termination, even without a current
    /// context. Keep only failed native releases for the next cleanup.
    pub fn release_images(&mut self, mut release: impl FnMut(Image) -> bool) -> bool {
        let mut ok = true;
        for slot in &mut self.images.entries {
            if let Some(entry) = slot {
                if release(entry.native) {
                    *slot = None;
                } else {
                    entry.token = 0;
                    ok = false;
                }
            }
        }
        ok
    }
}

#[cfg(test)]
mod limits {
    use super::*;
    use crate::objects::Failure;

    #[test]
    fn tokens_stop_before_wrapping_to_a_stale_handle() {
        let mut store = Store::new();
        let id = ContextId(1);
        store.open(id, ContextId(0)).unwrap();
        let ok = Failure {
            object: false,
            slot: false,
        };
        store.bind(id, Kind::Texture, 1, 0x0de1, 0, ok).unwrap();
        store.images.issued = u32::MAX - 1;
        let native = Image::dangling();
        assert_eq!(
            store.create_image(id, 1, 0, 0, |_| Ok(native)),
            Ok(u32::MAX)
        );
        assert!(store.release_images(|ptr| ptr == native));
        assert_eq!(
            store.create_image(id, 1, 0, 0, |_| unreachable!()),
            Err(Error::Allocation)
        );
        assert_eq!(store.image(0), None);
        assert_eq!(store.image(u32::MAX), None);
    }
}

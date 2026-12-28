// SPDX-License-Identifier: GPL-2.0-only
//! Early AArch64 handoff. Both pointers refer to separate, already mapped
//! FDTs. libfdt reads the bootloader's tree and edits only the RAM template.
#![cfg_attr(not(test), no_std)]

use core::ffi::{CStr, c_char, c_int};
use core::slice;

// Last resort after the kernel timer service starts, even when PID 1 stalls.
#[unsafe(no_mangle)]
pub static astonc_deadline: u32 = 105;

unsafe extern "C" {
    fn fdt_check_header(fdt: *const u8) -> c_int;
    fn fdt_path_offset(fdt: *const u8, name: *const c_char) -> c_int;
    fn fdt_getprop(fdt: *const u8, node: c_int, name: *const c_char, len: *mut c_int) -> *const u8;
    fn fdt_first_subnode(fdt: *const u8, parent: c_int) -> c_int;
    fn fdt_next_subnode(fdt: *const u8, node: c_int) -> c_int;
    fn fdt_add_subnode(fdt: *mut u8, parent: c_int, name: *const c_char) -> c_int;
    fn fdt_setprop_namelen(
        fdt: *mut u8,
        node: c_int,
        name: *const c_char,
        namelen: c_int,
        val: *const u8,
        len: c_int,
    ) -> c_int;
    fn fdt_appendprop(
        fdt: *mut u8,
        node: c_int,
        name: *const c_char,
        value: *const u8,
        len: c_int,
    ) -> c_int;
    fn fdt_num_mem_rsv(fdt: *const u8) -> c_int;
    fn fdt_get_mem_rsv(fdt: *const u8, slot: c_int, base: *mut u64, size: *mut u64) -> c_int;
    fn fdt_add_mem_rsv(fdt: *mut u8, base: u64, size: u64) -> c_int;
}

// Errors other than FDT_ERR_NOTFOUND invalidate the entire handoff.
type Result<T> = core::result::Result<T, ()>;
const NOT_FOUND: i32 = -1;
struct Fdt(*mut u8);
impl Fdt {
    fn node(&self, path: &CStr) -> Result<i32> {
        let n = unsafe { fdt_path_offset(self.0, path.as_ptr()) };
        (n >= 0).then_some(n).ok_or(())
    }
    fn prop(&self, n: i32, key: &CStr) -> Result<Option<&[u8]>> {
        let mut len = 0;
        let p = unsafe { fdt_getprop(self.0, n, key.as_ptr(), &mut len) };
        if p.is_null() {
            return (len == NOT_FOUND).then_some(None).ok_or(());
        }
        if len < 0 {
            return Err(());
        }
        // libfdt checks the structure bounds. An edit requires an exclusive
        // borrow so no returned slice outlives a move in the same blob.
        Ok(Some(unsafe { slice::from_raw_parts(p, len as usize) }))
    }
    fn set(&mut self, n: i32, name: &CStr, bytes: &[u8]) -> Result<()> {
        let rc = unsafe {
            fdt_setprop_namelen(
                self.0,
                n,
                name.as_ptr(),
                name.to_bytes().len() as i32,
                bytes.as_ptr(),
                bytes.len() as i32,
            )
        };
        (rc == 0).then_some(()).ok_or(())
    }
    fn append_chosen(&mut self, name: &CStr, bytes: &[u8]) -> Result<()> {
        let node = self.node(c"/chosen")?;
        let rc = unsafe {
            fdt_appendprop(
                self.0,
                node,
                name.as_ptr(),
                bytes.as_ptr(),
                bytes.len() as i32,
            )
        };
        (rc == 0).then_some(()).ok_or(())
    }
    fn each(&self, parent: i32, mut visit: impl FnMut(i32) -> Result<()>) -> Result<()> {
        let mut n = unsafe { fdt_first_subnode(self.0, parent) };
        while n >= 0 {
            visit(n)?;
            n = unsafe { fdt_next_subnode(self.0, n) };
        }
        (n == NOT_FOUND).then_some(()).ok_or(())
    }
    fn check_cells(&self, n: i32) -> Result<()> {
        for key in [c"#address-cells", c"#size-cells"] {
            if self.prop(n, key)? != Some(&2u32.to_be_bytes()[..]) {
                return Err(());
            }
        }
        Ok(())
    }
    fn ram(&self) -> Result<&[u8]> {
        self.check_cells(0)?;
        // sm8550.dtsi also has an empty memory@a0000000. A lookup
        // without the unit address can resolve to that placeholder.
        let mut active = None;
        self.each(0, |n| {
            if self.prop(n, c"device_type")? != Some(b"memory\0") {
                return Ok(());
            }
            if self.prop(n, c"linux,usable-memory")?.is_some() {
                return Err(());
            }
            let mut reg = self.prop(n, c"reg")?.ok_or(())?;
            if extent(&mut reg)?.is_some() && active.replace(n).is_some() {
                return Err(());
            }
            Ok(())
        })?;
        if self
            .prop(self.node(c"/chosen")?, c"linux,usable-memory-range")?
            .is_some()
        {
            return Err(());
        }
        self.prop(active.ok_or(())?, c"reg")?.ok_or(())
    }
    fn reserved(&self) -> Result<i32> {
        let n = self.node(c"/reserved-memory")?;
        self.check_cells(n)?;
        if self.prop(n, c"ranges")? != Some(&[][..]) {
            return Err(());
        }
        Ok(n)
    }
    fn protect(&mut self, parent: i32, index: u8, pair: &[u8; 16]) -> Result<bool> {
        let mut covered = false;
        self.each(parent, |n| {
            if self.prop(n, c"reg")? == Some(pair) && self.prop(n, c"no-map")?.is_some() {
                covered = true;
            }
            Ok(())
        })?;
        if covered {
            return Ok(false);
        }
        // Linux 7.3.9 uses only the first reg tuple of a reserved child.
        let mut key = *b"firmware-00\0";
        key[9] += index / 10;
        key[10] += index % 10;
        let n = unsafe { fdt_add_subnode(self.0, parent, key.as_ptr().cast()) };
        if n < 0 {
            return Err(());
        }
        self.set(n, c"reg", pair)?;
        self.set(n, c"no-map", &[])?;
        Ok(true)
    }
}

fn unpack(raw: &[u8; 16]) -> (u64, u64) {
    let x = u128::from_be_bytes(*raw);
    ((x >> 64) as u64, x as u64)
}

// A bootloader may coalesce contiguous banks or leave empty placeholders.
// Compare the entire ordered union, including holes, without allocating.
fn extent(input: &mut &[u8]) -> Result<Option<(u64, u64)>> {
    let mut range = None;
    while let Some((raw, rest)) = input.split_first_chunk::<16>() {
        let (base, len) = unpack(raw);
        if len != 0 {
            let end = base.checked_add(len).ok_or(())?;
            let start = match range {
                Some((_, prev)) if base < prev => return Err(()),
                Some((_, prev)) if base > prev => break,
                Some((start, _)) => start,
                None => base,
            };
            range = Some((start, end));
        }
        *input = rest;
    }
    if !input.len().is_multiple_of(16) {
        return Err(());
    }
    Ok(range)
}
fn check_ram(mut actual: &[u8], mut expected: &[u8], image: (u64, u64)) -> Result<()> {
    let mut contains_image = false;
    if image.0 >= image.1 {
        return Err(());
    }
    while let Some((lo, hi)) = extent(&mut expected)? {
        if extent(&mut actual)? != Some((lo, hi)) {
            return Err(());
        }
        contains_image |= image.0 >= lo && image.1 <= hi;
    }
    if extent(&mut actual)?.is_some() || !contains_image {
        return Err(());
    }
    Ok(())
}

fn panel(haystack: &[u8]) -> u8 {
    let has = |key: &[u8]| {
        haystack
            .windows(key.len())
            .any(|p| p.eq_ignore_ascii_case(key))
    };
    match (has(b"aa551"), has(b"vtdr6130")) {
        (true, false) => 1,
        (false, true) => 2,
        _ => 0,
    }
}

// Verify the actual reference and timing properties. Do not copy any
// vendor command tables or initialize the display during early handoff.
fn iris_link(tree: &Fdt) -> Result<bool> {
    let (Ok(display), Ok(light)) = (
        tree.node(c"/soc/qcom,dsi-display-primary"),
        tree.node(c"/soc/pxlw/pxlw,mdss_iris7p_cfg_aston_AA551_P_3_A0004_dsc_cmd"),
    ) else {
        return Ok(false);
    };
    let Some(phandle) = tree.prop(light, c"phandle")? else {
        return Ok(false);
    };
    Ok(phandle.len() == 4
        && phandle != [0; 4]
        && phandle != [255; 4]
        && tree.prop(display, c"pxlw,iris-lightup-config")? == Some(phandle))
}

fn aa551_timing(tree: &Fdt) -> Result<bool> {
    let (Ok(panel), Ok(modes)) = (
        tree.node(c"/soc/qcom,mdss_mdp@ae00000/qcom,mdss_dsi_panel_AA551_P_3_A0004_dsc_cmd"),
        tree.node(c"/soc/qcom,mdss_mdp@ae00000/qcom,mdss_dsi_panel_AA551_P_3_A0004_dsc_cmd/qcom,mdss-dsi-display-timings"),
    ) else {
        return Ok(false);
    };
    if tree.prop(panel, c"qcom,mdss-dsi-panel-type")? != Some(b"dsi_cmd_mode\0") {
        return Ok(false);
    }
    let mut found = false;
    tree.each(modes, |n| {
        #[cfg(aa551)]
        if tree.prop(n, c"qcom,mdss-dsi-panel-framerate")? != Some(&60u32.to_be_bytes())
            || tree.prop(n, c"qcom,mdss-dsc-slice-width")? != Some(&632u32.to_be_bytes())
            || tree.prop(n, c"qcom,mdss-dsc-slice-height")? != Some(&20u32.to_be_bytes())
            || tree.prop(n, c"qcom,mdss-dsc-bit-per-component")? != Some(&10u32.to_be_bytes())
            || tree.prop(n, c"qcom,mdss-dsc-bit-per-pixel")? != Some(&8u32.to_be_bytes())
        {
            return Ok(());
        }
        found |= tree.prop(n, c"qcom,mdss-dsi-panel-width")? == Some(&1264u32.to_be_bytes())
            && tree.prop(n, c"qcom,mdss-dsi-panel-height")? == Some(&2780u32.to_be_bytes())
            && tree.prop(n, c"qcom,compression-mode")? == Some(b"dsc\0");
        Ok(())
    })?;
    Ok(found)
}

fn prepare(live: &Fdt, board: &mut Fdt, image: (u64, u64)) -> Result<()> {
    let compat = live.prop(0, c"compatible")?.ok_or(())?;
    if !compat
        .split(|c| *c == 0)
        .any(|s| s == b"qcom,kalama" || s == b"qcom,sm8550")
    {
        return Err(());
    }
    let memory = live.ram()?;
    if memory.len() > 32 * 16 {
        return Err(());
    }
    check_ram(memory, board.ram()?, image)?;
    board.append_chosen(c"astonc,live-memory", memory)?;
    let mut count = 0u8;
    let mut added = 0u8;
    // Do not pass vendor device bindings, external initrds or boot arguments.
    // Keep each fixed reservation, including mapped buffers such as splash.
    live.each(live.reserved()?, |n| {
        let Some(mut bytes) = live.prop(n, c"reg")? else {
            return Ok(());
        };
        let nomap = live.prop(n, c"no-map")?.is_some();
        while let Some((pair, rest)) = bytes.split_first_chunk::<16>() {
            bytes = rest;
            let (base, size) = unpack(pair);
            if size == 0 {
                continue;
            }
            let end = base.checked_add(size).ok_or(())?;
            if base < image.1 && image.0 < end {
                return Err(());
            }
            if count >= 96 {
                return Err(());
            }
            added += board.protect(board.reserved()?, count, pair)? as u8;
            board.append_chosen(c"astonc,live-reg", pair)?;
            board.append_chosen(c"astonc,live-flags", &[nomap as u8])?;
            count += 1;
        }
        if !bytes.is_empty() {
            return Err(());
        }
        Ok(())
    })?;
    // The PJE110 source and Android inventory include at least 34 fixed labels.
    if count < 34 {
        return Err(());
    }
    // Some SM8550 firmware protects a full 16 KiB at the end of AOP.
    // The pinned board already keeps the first 4 KiB for chip information.
    // Exclude the remaining three pages as well, separately from live counts.
    let guard = (0x81cf_5000u128 << 64) | 0x3000;
    if image.0 < 0x81cf_8000 && image.1 > 0x81cf_5000 {
        return Err(());
    }
    board.protect(board.reserved()?, 96, &guard.to_be_bytes())?;
    let headers = unsafe { fdt_num_mem_rsv(live.0) };
    if !(0..=32).contains(&headers) {
        return Err(());
    }
    for i in 0..headers {
        let (mut base, mut size) = (0, 0);
        if unsafe { fdt_get_mem_rsv(live.0, i, &mut base, &mut size) } != 0
            || base.checked_add(size).is_none()
            || size == 0
            || unsafe { fdt_add_mem_rsv(board.0, base, size) } != 0
        {
            return Err(());
        }
        board.append_chosen(c"astonc,live-header", &base.to_be_bytes())?;
        board.append_chosen(c"astonc,live-header", &size.to_be_bytes())?;
    }
    let cmd = live
        .prop(live.node(c"/chosen")?, c"bootargs")?
        .unwrap_or_default();
    // Record panel selectors separately. The Iris routing property is a
    // board default, whereas the boot argument can identify the active panel.
    let route = match live.node(c"/soc/qcom,mdss_mdp@ae00000") {
        Ok(n) => panel(
            live.prop(n, c"pxlw,dsi-display-primary-active")?
                .unwrap_or_default(),
        ),
        Err(_) => 0,
    };
    let info = [
        2,
        count,
        added,
        headers as u8,
        panel(cmd),
        route,
        iris_link(live)? as u8,
        aa551_timing(live)? as u8,
    ];
    // A headless probe can report unknown hardware. A display probe must
    // reject it before the kernel registers even the first display driver.
    #[cfg(aa551)]
    if info != [2, 43, 19, 0, 1, 1, 1, 1] || memory.len() != 8 * 16 {
        return Err(());
    }
    board.set(board.node(c"/chosen")?, c"astonc,live-info", &info)?;
    Ok(())
}

/// # Safety
/// The kernel supplies separate 8-byte-aligned mappings valid for the full
/// libfdt sizes. Only the embedded board buffer is writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn astonc_select(
    live: *const u8,
    board: *mut u8,
    start: u64,
    end: u64,
) -> i32 {
    if live.is_null()
        || board.is_null()
        || live == board
        || unsafe { fdt_check_header(live) } != 0
        || unsafe { fdt_check_header(board) } != 0
    {
        return 0;
    }
    prepare(&Fdt(live.cast_mut()), &mut Fdt(board), (start, end)).is_ok() as i32
}

#[cfg(test)]
mod tests {
    use super::*;

    fn table(values: &[(u64, u64)]) -> Vec<u8> {
        values
            .iter()
            .flat_map(|&(a, b)| (u128::from(a) << 64 | u128::from(b)).to_be_bytes())
            .collect()
    }

    #[test]
    fn adjacent_banks_and_zero_size_are_valid() {
        let expected = table(&[(8, 8), (48, 2)]);
        let boot = table(&[(3, 0), (8, 4), (12, 4), (20, 0), (48, 2)]);
        assert_eq!(check_ram(&boot, &expected, (11, 16)), Ok(()));
        assert_eq!(check_ram(&boot, &expected, (48, 50)), Ok(()));
    }

    #[test]
    fn holes_order_bounds_and_image_span() {
        let expected = table(&[(8, 8), (48, 2)]);
        for boot in [
            table(&[(8, 7), (48, 3)]),
            table(&[(8, 8), (15, 2)]),
            table(&[(48, 2), (8, 8)]),
            table(&[(8, 8), (48, 2), (64, 3)]),
            table(&[(u64::MAX, 2)]),
            expected[..31].to_vec(),
        ] {
            assert!(check_ram(&boot, &expected, (9, 10)).is_err());
        }
        for img in [(8, 8), (7, 10), (9, 49), (30, 36), (49, 51)] {
            assert!(check_ram(&expected, &expected, img).is_err());
        }
    }

    #[test]
    fn panel_selectors_are_not_interchangeable() {
        assert_eq!(panel(b""), 0);
        assert_eq!(panel(b"root=/init"), 0);
        assert_eq!(panel(b"qcom,mdss_dsi_panel_AA551_P_3_A0004_dsc_cmd"), 1);
        assert_eq!(panel(b"VTDR6130"), 2);
        assert_eq!(panel(b"mdss_dsi_panel_aa551_p_3"), 1);
        assert_eq!(panel(b"AA551 vtdr6130"), 0);
    }
}

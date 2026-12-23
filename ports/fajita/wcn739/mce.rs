// SPDX-License-Identifier: GPL-2.0-or-later
//! The PR1.3 MCE subscriber has Qt meta-calls for two undefined radio
//! slots. Its existing onOfflineModeChanged(uint) dispatches all three
//! keys using bits 1, 0 and 2 of the original radio_states_ind value.
//! Keep the original factory, subscription, filtering and notifications.
#![no_std]

use core::ffi::c_void;

unsafe extern "C" {
    #[link_name = "_ZN20ContextSubscriberMCE9MCEPlugin20onOfflineModeChangedEj"]
    fn radio_states(plugin: *mut c_void, mask: u32);
}

#[unsafe(export_name = "_ZN20ContextSubscriberMCE9MCEPlugin23onWlanEnabledKeyChangedEj")]
unsafe extern "C" fn wlan(plugin: *mut c_void, mask: u32) {
    // Same ARMv7 C++ receiver and uint argument as the original slot.
    unsafe { radio_states(plugin, mask) }
}

#[unsafe(export_name = "_ZN20ContextSubscriberMCE9MCEPlugin27onInternetEnabledKeyChangedEj")]
unsafe extern "C" fn internet(plugin: *mut c_void, mask: u32) {
    unsafe { radio_states(plugin, mask) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[unsafe(export_name = "_ZN20ContextSubscriberMCE9MCEPlugin20onOfflineModeChangedEj")]
    unsafe extern "C" fn record(plugin: *mut c_void, mask: u32) {
        unsafe { *plugin.cast::<u32>() = mask }
    }

    #[test]
    fn forward_the_receiver_and_all_radio_bits() {
        for mask in [5, 1, 0, 2, 4, u32::MAX] {
            for slot in [wlan, internet] {
                let mut result = !mask;
                unsafe { slot(core::ptr::from_mut(&mut result).cast(), mask) };
                assert_eq!(result, mask);
            }
        }
    }
}

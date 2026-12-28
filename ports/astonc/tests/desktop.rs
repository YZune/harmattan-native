// SPDX-License-Identifier: GPL-2.0-only
//! Production desktop checks with no attached devices.
#[path = "../aa551.rs"]
pub mod aa551;
#[path = "../gui.rs"]
pub mod gui;
pub use gui::geometry;
#[cfg(replay)]
#[path = "edge.rs"]
pub mod direct;
#[cfg(not(replay))]
#[path = "../direct.rs"]
pub mod direct;
#[path = "../pages.rs"]
pub mod pages;
#[path = "../scene.rs"]
pub mod scene;
#[path = "../session.rs"]
pub mod session;
#[path = "../supplement.rs"]
pub mod supplement;
#[path = "../xroot.rs"]
pub mod xroot;

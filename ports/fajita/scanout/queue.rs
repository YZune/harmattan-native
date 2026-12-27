// SPDX-License-Identifier: GPL-2.0-or-later
//! Two ordered scanout slots. The writer may get one job ahead of retirement.
//! Only the producer can retire a slot, even after the writer finishes.
#![forbid(unsafe_code)]

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u32)]
enum Slot {
    #[default]
    Free,
    Reserved,
    Submitted,
    Writing,
    Presented,
    Lost,
    Failed,
    Disabled,
    Stopped,
}

#[derive(Default)]
#[cfg_attr(test, derive(Clone))]
#[repr(C)]
pub struct Queue {
    front: u32,
    slots: [Slot; 2],
}

#[derive(Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Action {
    Idle,
    Wait,
    Presented,
    Repaint,
    Stop,
}

#[derive(Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Decision {
    pub action: Action,
    pub slot: u32,
}

impl Queue {
    pub fn depth(&self) -> u32 {
        self.slots
            .iter()
            .filter(|s| !matches!(s, Slot::Free | Slot::Disabled | Slot::Stopped))
            .count() as u32
    }

    pub fn pending(&self) -> u32 {
        self.slots
            .iter()
            .filter(|s| matches!(s, Slot::Submitted | Slot::Writing))
            .count() as u32
    }

    pub fn full(&self) -> bool {
        self.pending() as usize == self.slots.len()
    }

    // Upload is done without holding the queue lock. Its slot is invisible
    // to the writer until both the GPU submission and job metadata are ready.
    pub fn reserve(&mut self) -> Option<u32> {
        if self
            .slots
            .iter()
            .any(|s| matches!(s, Slot::Reserved | Slot::Lost | Slot::Failed))
        {
            return None;
        }
        let index = (self.front + self.depth()) % 2;
        let slot = &mut self.slots[index as usize];
        if *slot != Slot::Free {
            return None;
        }
        *slot = Slot::Reserved;
        Some(index)
    }

    pub fn submit(&mut self, index: u32, ok: bool) -> bool {
        let Some(slot @ Slot::Reserved) = self.slots.get_mut(index as usize) else {
            return false;
        };
        // On a failed submission, drain any older write first. Its failure
        // takes precedence, in particular a lost KMS acknowledgement.
        *slot = if ok { Slot::Submitted } else { Slot::Lost };
        true
    }

    pub fn claim(&mut self) -> Option<u32> {
        let mut index = self.front;
        if self.slots[index as usize] == Slot::Presented {
            index ^= 1;
        }
        let slot = &mut self.slots[index as usize];
        if *slot != Slot::Submitted {
            return None;
        }
        *slot = Slot::Writing;
        Some(index)
    }

    pub fn complete(&mut self, index: u32, gpu_ok: bool, written: bool) -> bool {
        let Some(slot @ Slot::Writing) = self.slots.get_mut(index as usize) else {
            return false;
        };
        *slot = match (gpu_ok, written) {
            (true, true) => Slot::Presented,
            (false, false) => Slot::Lost,
            _ => Slot::Failed,
        };
        true
    }

    pub fn ready(&self) -> bool {
        matches!(
            self.slots[self.front as usize],
            Slot::Presented | Slot::Lost | Slot::Failed
        )
    }

    pub fn stop(&mut self) {
        self.slots = [Slot::Stopped; 2];
    }

    pub fn retire(&mut self, keep: u32) -> Decision {
        let slot = self.front;
        let action = match self.slots[slot as usize] {
            Slot::Presented => {
                self.slots[slot as usize] = Slot::Free;
                self.front ^= 1;
                Action::Presented
            }
            // Quarantine both GPU mappings. Only a GPU failure can fall
            // back to a full CPU repaint, never a failed display write.
            Slot::Lost => {
                self.slots = [Slot::Disabled; 2];
                Action::Repaint
            }
            Slot::Failed | Slot::Stopped => {
                self.stop();
                Action::Stop
            }
            Slot::Submitted | Slot::Writing if self.depth() > keep => Action::Wait,
            _ => Action::Idle,
        };
        Decision { action, slot }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Rows {
    pub begin: i32,
    pub end: i32,
}

impl Rows {
    // The inactive KMS page missed one change. Remember the actual damage,
    // not the union, so a full repaint ages out on the second flip.
    pub fn update(&mut self, change: Self) -> Self {
        if change.begin == change.end {
            return change;
        }
        let last = core::mem::replace(self, change);
        if last.begin == last.end {
            return change;
        }
        last.cover(change)
    }

    // Both ranges are nonempty here and when merging text damage.
    pub fn cover(self, other: Self) -> Self {
        Self {
            begin: self.begin.min(other.begin),
            end: self.end.max(other.end),
        }
    }
}

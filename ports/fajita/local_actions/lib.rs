// SPDX-License-Identifier: GPL-2.0-or-later
//! Two fixed, offline defaults on the configured desktop. Only the stock
//! Messaging UI can change the unread event after the fixture is created.
#![cfg_attr(not(test), no_std)]

use core::ffi::CStr;
type Text = &'static CStr;
const BOOK: Text = c"com.nokia.contacts";
const CARD: Text = c"com.nokia.maemo.meegotouch.Contacts";
const VIEW: Text = c"com.nokia.messaging-ui";
const SMS: Text = c"com.nokia.Messaging";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Step {
    Empty,
    Save(Text),
    Remove(i32),
    Subscribe,
    Group,
    Append(i32, Text, u32, bool),
    Summary(i32, i32, i32, i32),
    Message(i32, i32, bool),
    Delete(i32),
    Owner(Text),
    Watch(Text),
    Signal(i32, i32),
    Sender,
    SenderUid,
    Wait(Text),
    Tool(Text, Text, Text, i32, Option<Text>),
    Trace(Text, [i32; 4]),
}
use Step::*;

fn check(ok: bool, code: i32) -> Result<(), i32> {
    ok.then_some(()).ok_or(code)
}

// The stock GroupModel emits groupsUpdatedFull (2) when it has a cached
// Group, or groupsUpdated (1) with that group's ID. Both must originate
// from the watched UI connection. Neither alone proves a read.
fn read_receipt(
    qt: &mut impl FnMut(Step) -> i32,
    group: i32,
    first: i32,
    target: i32,
    view: i32,
) -> Result<i32, i32> {
    // Always collect the store and the original subscribed model even
    // when no notification arrived. A missing row is not an unread row.
    let read = if qt(Message(group, target, true)) == 1 {
        1
    } else if qt(Message(group, target, false)) == 1 {
        0
    } else {
        -1
    };
    let previous = qt(Message(group, first, true));
    let model = qt(Summary(group, target, 2, 0));
    check(qt(Trace(c"LOCAL tracker=%d read=%d previous=%d model=%d\n",
                   [target, read, previous, model])) == 1, 30)?;
    // The private queue was armed before launch. Drain after recording
    // Tracker, allowing at most 160 ms for additional bus input.
    let mut kind = 0;
    for _ in 0..32 {
        kind = qt(Signal(group, 5));
        if kind != 0 {
            break;
        }
    }
    let (sender, uid) = if kind > 0 { (qt(Sender), qt(SenderUid)) } else { (0, -1) };
    check(qt(Trace(c"LOCAL signal=%d group=%d sender=%d uid=%d\n",
                   [kind, group, sender, uid])) == 1, 29)?;
    check(matches!(kind, 1 | 2) && sender == view && uid == 1000, 22)?;
    check(model == 1 && previous == 1 && read == 1, 23)?;
    Ok(sender)
}

fn replay(mut qt: impl FnMut(Step) -> i32) -> Result<(), i32> {
    check(qt(Empty) == 1, 3)?;
    let card = qt(Save(c"Mira"));
    let book = qt(Owner(BOOK));
    check(card > 0 && book > 1, 4)?;
    // Contacts treats bare digits as an unsaved temporary card. The stock
    // highlight regexp accepts this prefix and Contacts then searches by
    // phone number. It remains text supplied to --string on both calls.
    let contact = c"opencontactcardforphonenumber";
    let highlight = c"tel:%1";
    check(qt(Tool(c"--string", c"--printdefault", highlight, 0, Some(contact))) == 1, 5)?;
    check(qt(Trace(c"LOCAL highlight=%d ui=%d\n", [card, book, 0, 0])) == 1, 26)?;
    check(qt(Tool(c"--string", c"--triggerdefault", highlight, 0, None)) == 1, 6)?;
    check(qt(Wait(c"/run/local-card")) == 1, 7)?;
    let service = qt(Owner(CARD));
    check(service == book && qt(Owner(BOOK)) == book, 8)?;
    check(qt(Trace(c"LOCAL opencontactcardforphonenumber=%d service=%d ui=%d\n",
                   [card, service, book, 0])) == 1, 9)?;

    // Remove the card only after returning to Home. The conversation now
    // uses the same number, timestamps and bodies as the history reference.
    check(qt(Wait(c"/run/local-message")) == 1 && qt(Remove(card)) == 1, 10)?;
    check(qt(Subscribe) == 1 && qt(Summary(0, 0, 0, 0)) == 1, 11)?;
    let group = qt(Group);
    check(group > 0, 12)?;
    let first = qt(Append(group, c"Harmattan PR1.3", 0, true));
    check(first > 0, 13)?;
    let target = qt(Append(group, c"Tracker", 60, false));
    check(target > 0 && first != target, 14)?;
    check(qt(Summary(group, target, 2, 1)) == 1 && qt(Message(group, first, true)) == 1
          && qt(Message(group, target, false)) == 1, 15)?;
    let message = c"message:%1";
    check(qt(Tool(c"--tracker", c"--printdefault", message, target, Some(c"showmessage"))) == 1, 16)?;
    // The original prestart queue activates com.nokia.Messaging at priority
    // two. Record both replies even if one name is absent or the bus fails.
    let standby = qt(Owner(SMS));
    let ui = qt(Owner(VIEW));
    check(qt(Trace(c"LOCAL messaging=%d ui=%d\n", [standby, ui, 0, 0])) == 1, 27)?;
    check(standby > 1 && standby == ui && standby != book, 17)?;
    check(qt(Watch(VIEW)) == standby, 28)?;
    check(qt(Trace(c"LOCAL showmessage=%d previous=%d group=%d\n",
                   [target, first, group, 0])) == 1, 18)?;
    check(qt(Tool(c"--tracker", c"--triggerdefault", message, target, None)) == 1, 19)?;
    check(qt(Wait(c"/run/local-opened")) == 1, 20)?;
    check(qt(Owner(SMS)) == standby && qt(Owner(VIEW)) == standby, 21)?;
    // The direct action shows the conversation. Its stock Inbox button
    // commits the read. Keep the model and signal queue alive until the
    // updated list has been captured, then verify before deleting anything.
    check(qt(Wait(c"/run/local-updated")) == 1, 31)?;
    let service = qt(Owner(SMS));
    let view = qt(Owner(VIEW));
    check(view == standby && service == standby, 32)?;
    let sender = read_receipt(&mut qt, group, first, target, view)?;
    check(qt(Trace(c"LOCAL read=%d service=%d ui=%d sender=%d\n",
                   [target, service, view, sender])) == 1, 24)?;
    check(qt(Delete(group)) == 1 && qt(Summary(0, 0, 0, 0)) == 1 && qt(Empty) == 1, 25)
}

#[cfg(not(test))]
mod arm {
    use super::*;
    use core::ffi::{c_char, c_void};
    type Session = *mut c_void;
    type Str = *const c_char;

    unsafe extern "C" {
        fn local_empty() -> bool;
        fn local_save(s: Session, name: Str) -> i32;
        fn local_remove(s: Session, id: i32) -> bool;
        fn local_subscribe(s: Session) -> bool;
        fn local_group(s: Session) -> i32;
        fn local_append(s: Session, group: i32, text: Str, offset: u32, read: bool) -> i32;
        fn local_summary(s: Session, group: i32, last: i32, total: i32, unread: i32) -> bool;
        fn local_message(group: i32, id: i32, read: bool) -> bool;
        fn local_delete(s: Session, id: i32) -> bool;
        fn local_owner(name: Str) -> i32;
        fn local_watch(s: Session, name: Str) -> i32;
        fn local_signal(s: Session, group: i32, timeout: i32) -> i32;
        fn local_sender(s: Session) -> i32;
        fn local_sender_uid(s: Session) -> i32;
        fn local_wait(marker: Str, timeout: i32) -> bool;
        fn local_tool(mode: Str, command: Str, format: Str, event: i32, expected: Str) -> bool;
        fn local_trace(format: Str, a: i32, b: i32, c: i32, d: i32) -> bool;
        fn abort() -> !;
    }

    // Qt owns the models for this single synchronous call. No pointer or
    // borrowed Qt data escapes the call, including on the first failure.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn local_replay(s: Session) -> i32 {
        replay(|step| unsafe {
            match step {
                Empty => local_empty() as i32,
                Save(name) => local_save(s, name.as_ptr()),
                Remove(id) => local_remove(s, id) as i32,
                Subscribe => local_subscribe(s) as i32,
                Group => local_group(s),
                Append(g, text, offset, read) => local_append(s, g, text.as_ptr(), offset, read),
                Summary(g, last, total, unread) => local_summary(s, g, last, total, unread) as i32,
                Message(g, id, read) => local_message(g, id, read) as i32,
                Delete(g) => local_delete(s, g) as i32,
                Owner(name) => local_owner(name.as_ptr()),
                Watch(name) => local_watch(s, name.as_ptr()),
                Signal(g, timeout) => local_signal(s, g, timeout),
                Sender => local_sender(s),
                SenderUid => local_sender_uid(s),
                Wait(path) => local_wait(path.as_ptr(), 15000) as i32,
                Tool(mode, command, format, event, expected) => local_tool(
                    mode.as_ptr(), command.as_ptr(), format.as_ptr(), event,
                    expected.map_or(core::ptr::null(), CStr::as_ptr),
                ) as i32,
                Trace(format, [a, b, c, d]) => local_trace(format.as_ptr(), a, b, c, d) as i32,
            }
        }).err().unwrap_or(0)
    }

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
        unsafe { abort() }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Fake only the Qt, bus and process replies. Every decision, including
    // which ID and mode to pass to lca-tool, is made by replay().
    fn trial(mut reply: impl FnMut(Step, i32) -> i32) -> (Result<(), i32>, Vec<Step>) {
        let mut steps = Vec::new();
        let result = replay(|step| {
            steps.push(step);
            let value = match step {
                Save(_) => 15,
                Group => 25,
                Append(_, _, _, true) => 43,
                Append(_, _, _, false) => 67,
                Owner(name) if name == BOOK || name == CARD => 31,
                Owner(name) if name == VIEW || name == SMS => 52,
                Owner(_) => -1,
                Watch(name) if name == VIEW => 52,
                Signal(25, 5) => 2,
                Sender => 52,
                SenderUid => 1000,
                _ => 1,
            };
            reply(step, value)
        });
        (result, steps)
    }

    #[test]
    fn only_phone_highlight_and_the_unread_tracker_row() {
        let (result, steps) = trial(|_, n| n);
        assert_eq!(result, Ok(()));
        let calls: Vec<_> = steps.iter().copied().filter(|step| matches!(step, Tool(..))).collect();
        assert_eq!(calls, [
            Tool(c"--string", c"--printdefault", c"tel:%1", 0, Some(c"opencontactcardforphonenumber")),
            Tool(c"--string", c"--triggerdefault", c"tel:%1", 0, None),
            Tool(c"--tracker", c"--printdefault", c"message:%1", 67, Some(c"showmessage")),
            Tool(c"--tracker", c"--triggerdefault", c"message:%1", 67, None),
        ]);
        let reads: Vec<_> = steps.iter().copied()
            .filter(|step| matches!(step, Message(..) | Summary(..) | Watch(..) | Signal(..) | Sender | SenderUid)).collect();
        assert_eq!(reads, [
            Summary(0, 0, 0, 0), Summary(25, 67, 2, 1), Message(25, 43, true),
            Message(25, 67, false), Watch(VIEW), Message(25, 67, true), Message(25, 43, true),
            Summary(25, 67, 2, 0), Signal(25, 5), Sender, SenderUid, Summary(0, 0, 0, 0),
        ]);
        let trigger = steps.iter().position(|s| *s == calls[3]).unwrap();
        assert_eq!(&steps[trigger+1..trigger+8], &[
            Wait(c"/run/local-opened"), Owner(SMS), Owner(VIEW),
            Wait(c"/run/local-updated"), Owner(SMS), Owner(VIEW), Message(25, 67, true),
        ]);
        assert!(steps.contains(&Remove(15)) && steps.ends_with(&[Delete(25), Summary(0, 0, 0, 0), Empty]));
        for pos in 0..steps.len() {
            let mut i = 0;
            let (failed, _) = trial(|_, n| {
                i += 1;
                if i == pos + 1 { -1 } else { n }
            });
            assert!(failed.is_err(), "ignored failure at {:?}", steps[pos]);
        }
    }

    #[test]
    fn no_fallback_on_wrong_default_or_missing_standby() {
        for (failure, triggers) in [
            (Tool(c"--string", c"--printdefault", c"tel:%1", 0, Some(c"opencontactcardforphonenumber")), 0),
            (Tool(c"--tracker", c"--printdefault", c"message:%1", 67, Some(c"showmessage")), 1),
            (Owner(VIEW), 1), (Owner(SMS), 1),
        ] {
            let (result, steps) = trial(|step, n| if step == failure { 0 } else { n });
            assert!(result.is_err());
            assert_eq!(steps.iter().filter(|s| matches!(s, Tool(_, _, _, _, None))).count(), triggers);
            if let Owner(name) = failure {
                let ids = if name == VIEW { [52, 0, 0, 0] } else { [0, 52, 0, 0] };
                assert_eq!(result, Err(17));
                assert!(steps.contains(&Trace(c"LOCAL messaging=%d ui=%d\n", ids)));
            }
        }
    }

    #[test]
    fn a_new_messaging_process_cannot_take_over_either_name() {
        for (marker, code) in [(c"/run/local-opened", 21), (c"/run/local-updated", 32)] {
            for names in [[SMS, SMS], [VIEW, VIEW], [SMS, VIEW]] {
                let mut captured = false;
                let (result, steps) = trial(|step, n| {
                    captured |= step == Wait(marker);
                    if captured && matches!(step, Owner(name) if names.contains(&name)) { 53 } else { n }
                });
                assert_eq!(result, Err(code));
                assert!(!steps.contains(&Delete(25)));
            }
        }
    }

    #[test]
    fn missing_inbox_capture_stops_before_post_action_reads_and_cleanup() {
        let (result, steps) = trial(|step, n| if step == Wait(c"/run/local-updated") { 0 } else { n });
        assert_eq!(result, Err(31));
        assert!(steps.contains(&Wait(c"/run/local-opened")));
        assert!(!steps.contains(&Message(25, 67, true)) && !steps.contains(&Delete(25)));
    }

    #[test]
    fn queued_group_ids_still_require_the_reader_model_and_both_rows() {
        let mut polls = 0;
        let (result, steps) = trial(|step, n| {
            if step == Signal(25, 5) {
                polls += 1;
                if polls == 1 { 0 } else { 1 }
            } else {
                n
            }
        });
        assert_eq!(result, Ok(()));
        assert!(steps.contains(&Trace(c"LOCAL signal=%d group=%d sender=%d uid=%d\n", [1, 25, 52, 1000])));
        for missing in [Sender, SenderUid, Message(25, 43, true), Message(25, 67, true), Summary(25, 67, 2, 0)] {
            let (result, _) = trial(|step, n| match step {
                Signal(25, 5) => 1,
                _ if step == missing => 0,
                _ => n,
            });
            assert!(result.is_err());
        }
    }

    #[test]
    fn missing_signal_never_hides_the_store_or_live_model_outcome() {
        for state in [-1, 0, 1] {
            let mut opened = false;
            let (result, steps) = trial(|step, n| {
                opened |= step == Wait(c"/run/local-opened");
                match step {
                    Message(25, 67, true) => i32::from(state == 1),
                    Message(25, 67, false) if opened => i32::from(state == 0),
                    Signal(25, 5) => 0,
                    Summary(25, 67, 2, 0) => i32::from(state == 1),
                    _ => n,
                }
            });
            assert_eq!(result, Err(22));
            assert!(steps.contains(&Trace(c"LOCAL tracker=%d read=%d previous=%d model=%d\n",
                                          [67, state, 1, i32::from(state == 1)])));
            assert!(steps.contains(&Trace(c"LOCAL signal=%d group=%d sender=%d uid=%d\n", [0, 25, 0, -1])));
            assert!(!steps.contains(&Delete(25)));
        }
    }

    #[test]
    fn wrong_group_event_owner_or_sender_never_acknowledges() {
        for (bad, value, code) in [
            (Owner(CARD), 32, 8),
            (Group, 0, 12),
            (Append(25, c"Tracker", 60, false), 43, 14),
            (Message(25, 67, false), 0, 15),
            (Owner(SMS), 53, 17),
            (Watch(VIEW), 31, 28),
            (Sender, 31, 22),
            (SenderUid, 0, 22),
            (Signal(25, 5), -2, 22),
            (Signal(25, 5), 3, 22),
            (Summary(25, 67, 2, 0), 0, 23),
            (Message(25, 67, true), 0, 23),
        ] {
            let (result, _) = trial(|step, n| if step == bad { value } else { n });
            assert_eq!(result, Err(code));
        }
    }
}

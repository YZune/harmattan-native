// SPDX-License-Identifier: GPL-2.0-or-later
//! Accept only a public IPv4 peer and a bounded, expected HTTPS response.
//! No response body or address is part of the USB protocol.
#![cfg_attr(not(test), no_std)]

const LIMIT: usize = 16 * 1024;

#[unsafe(no_mangle)]
pub extern "C" fn wcn_public(ip: u32) -> bool {
    !matches!(
        ip.to_be_bytes(),
        [0 | 10 | 127 | 224..=255, ..]
            | [100, 64..=127, ..]
            | [169, 254, ..]
            | [172, 16..=31, ..]
            | [192, 0, 0 | 2, _]
            | [192, 88, 99, _]
            | [192, 168, ..]
            | [198, 18..=19, ..]
            | [198, 51, 100, _]
            | [203, 0, 113, _]
    )
}

fn expected(site: i32, body: &[u8]) -> bool {
    let has = |token: &[u8]| {
        body.windows(token.len())
            .any(|v| v.eq_ignore_ascii_case(token))
    };
    if has(b"<form") {
        return false;
    }
    match site {
        1 => has(b"<title>success</title>") && has(b"<body>success</body>"),
        // The lightweight document can omit the heading. Check the actual
        // description and closing paragraph in either layout.
        2 => {
            has(b"<title>example domain</title>")
                && has(b"<p>this domain is for use in documentation examples")
                && has(b"</p>")
        }
        _ => false,
    }
}

#[repr(C)]
pub struct Reply {
    used: usize,
    body: [u8; LIMIT],
}

#[unsafe(no_mangle)]
pub extern "C" fn wcn_expected(site: i32, reply: &Reply) -> bool {
    reply
        .body
        .get(..reply.used)
        .is_some_and(|b| expected(site, b))
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe extern "C" {
        fn _exit(status: i32) -> !;
    }
    unsafe { _exit(29) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn public_peer_only() {
        for addr in [
            [127, 0, 0, 1],
            [192, 168, 1, 1],
            [10, 2, 3, 4],
            [100, 64, 1, 1],
            [169, 254, 4, 5],
            [172, 31, 1, 2],
            [198, 18, 1, 1],
            [192, 0, 2, 7],
            [224, 0, 0, 1],
            [255, 255, 255, 255],
        ] {
            assert!(!wcn_public(u32::from_be_bytes(addr)));
        }
        assert!(wcn_public(u32::from_be_bytes([93, 184, 216, 34])));
    }

    #[test]
    fn reject_captive_or_truncated_body() {
        let sample = b"<TITLE>Success</TITLE></HEAD><BODY>Success</BODY>";
        let mut reply = Reply {
            used: sample.len(),
            body: [0; LIMIT],
        };
        reply.body[..sample.len()].copy_from_slice(sample);
        assert!(wcn_expected(1, &reply));
        assert!(!wcn_expected(2, &reply));
        reply.used -= 1;
        assert!(!wcn_expected(1, &reply));
        reply.used = LIMIT + 1;
        assert!(!wcn_expected(1, &reply));
        let text = b"<title>Example Domain</title><body><p>This domain is for use in documentation examples.</p>";
        assert!(expected(2, text));
        assert!(!expected(2, &text[..text.len() - 1]));
        assert!(!expected(1, text));
        assert!(!expected(2, b"<title>Example Domain</title><p>Sign in</p>"));
        assert!(!expected(
            2,
            b"<title>Example Domain</title><h1>Example Domain</h1>"
        ));
        assert!(!expected(
            2,
            &[text.as_slice(), b"<form>Login</form>"].concat()
        ));
    }
}

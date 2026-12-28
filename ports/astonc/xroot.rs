// SPDX-License-Identifier: GPL-2.0-only
//! Observe the one local PR1.3 X server. The desktop also registers an
//! unmapped input-only swap listener. All visible windows belong to PR1.3.
#![forbid(unsafe_code)]
use std::io::{self, Read, Write};
use std::os::unix::net::UnixStream;
use std::time::Duration;

#[cfg(desktop)]
#[path = "windows.rs"]
pub mod windows;

pub const WIDTH: usize = 854;
pub const HEIGHT: usize = 480;
pub const BYTES: usize = WIDTH * HEIGHT * 4;

fn word(p: &[u8], at: usize) -> u16 {
    u16::from_le_bytes(p[at..at + 2].try_into().unwrap())
}

fn long(p: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(p[at..at + 4].try_into().unwrap())
}

fn valid(ok: bool) -> io::Result<()> {
    ok.then_some(())
        .ok_or_else(|| io::ErrorKind::InvalidData.into())
}

// X11 protocol version 11, little-endian, single 24-bit TrueColor root.
// The server uses the standard 32-bit XRGB scanline format.
fn screen(data: &[u8]) -> io::Result<u32> {
    valid(data.len() >= 32 && long(data, 0) == 10905000 && data[20] == 1 && data[22] == 0)?;
    let start = 32 + (word(data, 16) as usize).next_multiple_of(4);
    let offset = start + 8 * data[21] as usize;
    valid(data.len() >= offset + 40)?;
    valid(
        data[start..offset]
            .chunks_exact(8)
            .any(|f| f[..3] == [24, 32, 32]),
    )?;
    let root = &data[offset..];
    valid(
        long(root, 0) != 0
            && word(root, 20) as usize == WIDTH
            && word(root, 22) as usize == HEIGHT
            && root[38] == 24,
    )?;
    Ok(long(root, 0))
}

pub struct Reader {
    stream: UnixStream,
    seq: u16,
    root: u32,
    #[cfg(desktop)]
    pub swaps: windows::Swaps,
}

impl Reader {
    pub fn open() -> io::Result<Self> {
        let mut stream = UnixStream::connect("/tmp/.X11-unix/X0")?;
        let timeout = Some(Duration::from_secs(2));
        stream.set_read_timeout(timeout)?;
        stream.set_write_timeout(timeout)?;
        stream.write_all(&[b'l', 0, 11, 0, 0, 0, 0, 0, 0, 0, 0, 0])?;
        let mut header = [0; 8];
        stream.read_exact(&mut header)?;
        valid(header[0] == 1 && word(&header, 2) == 11 && word(&header, 4) == 0)?;
        let mut data = vec![0; word(&header, 6) as usize * 4];
        stream.read_exact(&mut data)?;
        let mut reader = Self {
            stream,
            seq: 0,
            root: screen(&data)?,
            #[cfg(desktop)]
            swaps: windows::Swaps::new(long(&data, 4)),
        };
        // XTEST GrabControl affects only our reader. Keep reading during a
        // server grab by Nokia Swipe. Do not request any simulated input.
        let xt = reader.request(&[
            98, 0, 4, 0, 5, 0, 0, 0, b'X', b'T', b'E', b'S', b'T', 0, 0, 0,
        ])?;
        valid(long(&xt, 4) == 0 && xt[8] == 1 && xt[9] >= 128)?;
        reader.send(&[xt[9], 3, 2, 0, 1, 0, 0, 0])?;
        Ok(reader)
    }

    fn send(&mut self, message: &[u8]) -> io::Result<()> {
        valid(message.len() >= 4 && word(message, 2) as usize * 4 == message.len())?;
        self.seq = self.seq.wrapping_add(1);
        self.stream.write_all(message)
    }

    fn request(&mut self, message: &[u8]) -> io::Result<[u8; 32]> {
        self.send(message)?;
        let mut reply = [0; 32];
        // A mapping change can be sent to all X clients without a mask.
        for _ in 0..256 {
            self.stream.read_exact(&mut reply)?;
            if reply[0] == 34 {
                continue;
            }
            #[cfg(desktop)]
            if self.swaps.event(&reply)? {
                continue;
            }
            valid(reply[0] == 1 && word(&reply, 2) == self.seq)?;
            return Ok(reply);
        }
        Err(io::ErrorKind::InvalidData.into())
    }

    pub fn pixels(&mut self, frame: &mut [u8]) -> io::Result<()> {
        valid(frame.len() == BYTES)?;
        let mut request = [0; 20];
        request[..4].copy_from_slice(&[73, 2, 5, 0]); // GetImage, ZPixmap
        request[4..8].copy_from_slice(&self.root.to_le_bytes());
        request[12..14].copy_from_slice(&(WIDTH as u16).to_le_bytes());
        request[14..16].copy_from_slice(&(HEIGHT as u16).to_le_bytes());
        request[16..].fill(255);
        let header = self.request(&request)?;
        valid(header[1] == 24 && long(&header, 4) as usize == BYTES / 4)?;
        self.stream.read_exact(frame)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bounded_root_geometry_and_format() {
        let mut data = vec![0; 84];
        data[..4].copy_from_slice(&10905000u32.to_le_bytes());
        data[16] = 1;
        data[20] = 1;
        data[21] = 1;
        data[36..39].copy_from_slice(&[24, 32, 32]);
        data[44] = 3;
        data[64..66].copy_from_slice(&854u16.to_le_bytes());
        data[66..68].copy_from_slice(&480u16.to_le_bytes());
        data[82] = 24;
        assert_eq!(screen(&data).unwrap(), 3);
        for n in 0..data.len() {
            assert!(screen(&data[..n]).is_err());
        }
        for at in [0, 16, 20, 21, 22, 36, 37, 38, 44, 64, 66, 82] {
            let mut wrong = data.clone();
            wrong[at] = if at == 44 { 0 } else { 255 };
            assert!(screen(&wrong).is_err());
        }
    }
    #[test]
    fn x_errors_and_crossed_replies_are_rejected() {
        for (kind, seq) in [(0, 1), (1, 2), (34, 1), (1, 1)] {
            let (a, mut b) = UnixStream::pair().unwrap();
            let mut reader = Reader {
                stream: a,
                seq: 0,
                root: 3,
                #[cfg(desktop)]
                swaps: windows::Swaps::new(0x200000),
            };
            let mut h = [0; 32];
            h[0] = kind;
            h[2] = seq;
            b.write_all(&h).unwrap();
            b.shutdown(std::net::Shutdown::Write).unwrap();
            assert_eq!(
                reader.request(&[43, 0, 1, 0]).is_ok(),
                (kind, seq) == (1, 1)
            );
        }
    }
}

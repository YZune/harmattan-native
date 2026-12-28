// SPDX-License-Identifier: GPL-2.0-or-later
//! Resolve only the selected cellular services exported by the same remote
//! node as SDM845 IPA. Keep QRTR node and port numbers inside this module.
use core::fmt;

pub const UIM: u32 = 0x0b;
pub const DMS: u32 = 2;
pub const NAS: u32 = 3;
pub const IMSA: u32 = 0x21;
const IPA: u32 = 0x31;
const IPA_INSTANCE: u32 = 0x201;
const CTRL: u32 = 0xffff_fffe;
const LEGACY_CTRL: u32 = 0xffff;
const BCAST: u32 = u32::MAX;
pub const LOOKUPS: &[(&str, u32)] = &[
    ("ipa", IPA),
    ("uim", UIM),
    ("nas", NAS),
    ("wda", 0x1a),
    ("wds", 1),
    ("wms", 5),
    ("voice", 9),
    ("imsa", IMSA),
    ("dms", DMS),
    #[cfg(ims)]
    ("ims", 0x12),
    #[cfg(any(data, ims))]
    ("dpm", 0x2f),
];

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Address {
    pub node: u32,
    pub port: u32,
}

impl Address {
    pub const fn control(local: u32) -> Self {
        Self {
            node: local,
            port: CTRL,
        }
    }
}

pub fn lookup(index: usize) -> [u8; 20] {
    let mut bytes = [0; 20];
    let service = LOOKUPS[index].1;
    bytes[0] = 10; // QRTR_TYPE_NEW_LOOKUP
    bytes[4..8].copy_from_slice(&service.to_le_bytes());
    if service == IPA {
        bytes[8..12].copy_from_slice(&IPA_INSTANCE.to_le_bytes());
    }
    bytes
}

#[derive(Clone, Copy)]
struct Endpoint {
    service: u32,
    instance: u32,
    port: u32,
}

const EMPTY: Endpoint = Endpoint {
    service: 0,
    instance: 0,
    port: 0,
};
const LIMIT: usize = 64;

pub struct Inventory {
    node: Option<u32>,
    entries: [Endpoint; LIMIT],
    used: usize,
}

impl Inventory {
    pub const fn new() -> Self {
        Self {
            node: None,
            entries: [EMPTY; LIMIT],
            used: 0,
        }
    }

    // One outstanding filtered lookup. Each has its own all-zero end
    // marker. Once listed, an endpoint cannot change during this run.
    pub fn notice(
        &mut self,
        local: u32,
        pending: Option<usize>,
        from: Address,
        bytes: &[u8],
    ) -> Option<bool> {
        if from != Address::control(local) || bytes.len() != 20 {
            return None;
        }
        let read = |i| u32::from_le_bytes(bytes[i..i + 4].try_into().unwrap());
        let (cmd, service, instance, node, port) = (read(0), read(4), read(8), read(12), read(16));
        if cmd != 4 {
            return None;
        } // NEW_SERVER only, including the terminator
        let expected = LOOKUPS.get(pending?)?.1;
        if service | instance | node | port == 0 {
            return self.node.map(|_| true);
        }
        if service != expected || node == BCAST || matches!(port, 0 | LEGACY_CTRL) || port >= CTRL {
            return None;
        }
        if service == IPA {
            if node == local || self.node.is_some() || instance != IPA_INSTANCE {
                return None;
            }
            self.node = Some(node);
        } else if node != self.node? {
            // Services on the AP or a different DSP cannot be selected.
            return Some(false);
        }
        if self.entries[..self.used].iter().any(|e| e.port == port)
            || self.filter(service).count() >= 16
        {
            return None;
        }
        *self.entries.get_mut(self.used)? = Endpoint {
            service,
            instance,
            port,
        };
        self.used += 1;
        Some(false)
    }

    fn filter(&self, service: u32) -> impl Iterator<Item = &Endpoint> {
        self.entries[..self.used]
            .iter()
            .filter(move |e| e.service == service)
    }

    pub fn versions(&self, service: u32) -> Versions<'_> {
        Versions(self, service)
    }

    // Never guess a subscription. Only an unambiguous v1, instance 0
    // can receive a status request. Other instances are inventory only.
    pub fn target(&self, service: u32) -> Result<Address, &'static str> {
        self.version(service, 1)
    }

    #[cfg(any(test, voice))]
    pub fn voice(&self) -> Result<Address, &'static str> {
        self.version(9, 2)
    }

    fn version(&self, service: u32, version: u32) -> Result<Address, &'static str> {
        let mut candidates = self.filter(service).filter(|e| e.instance == version);
        let Some(first) = candidates.next() else {
            return Err(if self.filter(service).next().is_none() {
                "missing"
            } else {
                "unselected"
            });
        };
        if candidates.next().is_some() {
            return Err("unselected");
        }
        Ok(Address {
            node: self.node.ok_or("missing")?,
            port: first.port,
        })
    }
}

pub struct Versions<'a>(&'a Inventory, u32);

impl fmt::Display for Versions<'_> {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let mut any = false;
        for e in self.0.filter(self.1) {
            if any {
                f.write_str(",")?;
            }
            // drivers/soc/qcom/qmi_interface.c splits this little-endian
            // value into a low version byte and the remaining instance.
            write!(f, "{}/{}", e.instance & 0xff, e.instance >> 8)?;
            any = true;
        }
        if !any {
            f.write_str("missing")?;
        }
        Ok(())
    }
}

// SPDX-License-Identifier: GPL-2.0-or-later
//! Read-only 6T board check for the offline PR1.3 connectivity service.
//! Only sysfs metadata is read. Never open the shared memory or a block device.
#![forbid(unsafe_code)]

use std::fs;
use std::path::Path;
use std::process::{Command, ExitCode};

const DISABLED: [(&str, &[u8]); 3] = [
    ("remoteproc@4080000", b"qcom,sdm845-mss-pil\0"),
    ("ipa@1e40000", b"qcom,sdm845-ipa\0"),
    ("wifi@18800000", b"qcom,wcn3990-wifi\0"),
];
const DRIVERS: [&str; 9] = [
    "qcom_q6v5_mss",
    "ipa",
    "ath10k_snoc",
    "ath10k_core",
    "ath",
    "mac80211",
    "cfg80211",
    "rfkill",
    "libarc4",
];

type Check = Result<(), &'static str>;

fn expect(dir: &Path, file: &'static str, expected: &[u8]) -> Check {
    if fs::read(dir.join(file)).as_deref().ok() != Some(expected) {
        return Err(file);
    }
    Ok(())
}

fn reservation(dir: &Path, address: u64, size: u64) -> Check {
    let mut cells = [0u8; 16];
    cells[..8].copy_from_slice(&address.to_be_bytes());
    cells[8..].copy_from_slice(&size.to_be_bytes());
    expect(dir, "reg", &cells)?;
    expect(dir, "no-map", b"")
}

fn offline(sys: &Path, control: bool) -> Check {
    let tree = sys.join("firmware/devicetree/base");
    expect(&tree, "compatible", b"oneplus,fajita\0qcom,sdm845\0")?;
    for (node, compatible) in DISABLED {
        let dir = tree.join("soc@0").join(node);
        expect(&dir, "compatible", compatible)?;
        expect(&dir, "status", b"disabled\0")?;
    }
    let memory = tree.join("reserved-memory");
    // The board reserves both regions. rmtfs_mem exports only the middle
    // 2 MiB of the new region after subtracting a 4 KiB page at either end.
    reservation(
        &memory.join("removed-region@88f00000"),
        0x88f00000,
        0x1c00000,
    )?;
    let rmtfs = memory.join("rmtfs-region@f5b00000");
    reservation(&rmtfs, 0xf5b00000, 0x202000)?;
    expect(&rmtfs, "compatible", b"qcom,rmtfs-mem\0")?;
    expect(&rmtfs, "qcom,use-guard-pages", b"")?;
    expect(&rmtfs, "qcom,client-id", &1u32.to_be_bytes())?;
    expect(&rmtfs, "qcom,vmid", &15u32.to_be_bytes())?;
    let export = sys.join("class/rmtfs/qcom_rmtfs_mem1");
    expect(&export, "client_id", b"1\n")?;
    expect(&export, "phys_addr", b"0x00000000f5b01000\n")?;
    expect(&export, "size", b"0x0000000000200000\n")?;
    let mut present = 0;
    for entry in fs::read_dir(sys.join("module")).map_err(|_| "modules")? {
        let name = entry.map_err(|_| "modules")?.file_name();
        if control && (name == "cfg80211" || name == "rfkill") {
            present += 1;
        } else if DRIVERS.iter().any(|driver| name == *driver) {
            return Err("driver");
        }
    }
    if control
        && (present != 2
            || fs::read_dir(sys.join("class/ieee80211"))
                .map_err(|_| "phy")?
                .next()
                .is_some())
    {
        return Err("phy");
    }
    let mut net = fs::read_dir(sys.join("class/net")).map_err(|_| "net")?;
    if !matches!(net.next(), Some(Ok(entry)) if entry.file_name() == "lo") || net.next().is_some() {
        return Err("net");
    }
    Ok(())
}

#[cfg(any(nl80211, test))]
fn no_phy_report(events: &[u8]) -> bool {
    // Two generic netlink sockets, scan and MLME subscriptions. Both
    // SIOCGIFINDEX and SIOCGIFHWADDR must then report ENODEV.
    events == b"genl 0\ngenl 0\njoin 0\njoin 0\nindex 19\naddress 19\n"
}

// ARM compat syscall results only. No interpretation of a bare exit code.
#[cfg(nl80211)]
fn no_interface() -> Check {
    let result = Command::new("/bin/wlancond-check")
        .output()
        .map_err(|_| "exec")?;
    if result.status.code() != Some(1)
        || !result.stderr.is_empty()
        || !no_phy_report(&result.stdout)
    {
        use std::os::unix::process::ExitStatusExt;
        println!(
            "ICD_WLAN exit={} signal={} size={}",
            result.status.code().unwrap_or(-1),
            result.status.signal().unwrap_or(0),
            result.stdout.len()
        );
        return Err("wlancond-exit");
    }
    println!("ICD_WLAN foreground=1 exit=1 blocked=no-interface");
    Ok(())
}

fn probe() -> Check {
    let mut args = std::env::args_os().skip(1);
    let sys = Path::new("/sys");
    match (args.next(), args.next()) {
        (Some(stage), None) if stage == "before" => {
            offline(sys, false)?;
            // Exercise the original ARM loader and dependencies, without
            // entering daemon startup or forwarding arbitrary child output.
            let output = Command::new("/usr/sbin/wlancond")
                .arg("--version")
                .output()
                .map_err(|_| "wlancond")?;
            if !output.status.success() || output.stdout != b"WLAN Connection Daemon 4.0.105+0m8\n"
            {
                return Err("version");
            }
            println!("ICD_VERSION wlancond=4.0.105+0m8");
        }
        #[cfg(nl80211)]
        (Some(stage), None) if stage == "daemon" => {
            offline(sys, true)?;
            return no_interface();
        }
        (Some(stage), None) if stage == "after" => {
            offline(sys, cfg!(nl80211))?;
            if cfg!(nl80211) {
                println!(
                    "BOARD mss=disabled ipa=disabled wcn=disabled rmtfs=guarded nl80211=1 phy=0 net=lo"
                );
                return Ok(());
            }
        }
        _ => return Err("stage"),
    }
    println!("BOARD mss=disabled ipa=disabled wcn=disabled rmtfs=guarded drivers=0 net=lo");
    Ok(())
}

fn main() -> ExitCode {
    match probe() {
        Ok(()) => ExitCode::SUCCESS,
        Err(stage) => {
            println!("BOARD rejected={stage}");
            ExitCode::FAILURE
        }
    }
}

#[test]
fn offline_only() {
    let sys = Path::new(".");
    assert_eq!(offline(sys, false), Ok(()));
    for driver in DRIVERS {
        let module = sys.join("module").join(driver);
        fs::create_dir(&module).unwrap();
        assert_eq!(offline(sys, false), Err("driver"));
        fs::remove_dir(module).unwrap();
    }
    let phy = sys.join("class/ieee80211");
    fs::create_dir(&phy).unwrap();
    for name in ["rfkill", "cfg80211"] {
        assert_eq!(offline(sys, true), Err("phy"));
        fs::create_dir(sys.join("module").join(name)).unwrap();
    }
    assert_eq!(offline(sys, true), Ok(()));
    fs::create_dir(phy.join("phy0")).unwrap();
    assert_eq!(offline(sys, true), Err("phy"));
    fs::remove_dir(phy.join("phy0")).unwrap();
    fs::remove_dir(phy).unwrap();
    for name in ["rfkill", "cfg80211"] {
        fs::remove_dir(sys.join("module").join(name)).unwrap();
    }
    for interface in ["rmnet_ipa0", "wlan0", "usb0"] {
        let net = sys.join("class/net").join(interface);
        fs::create_dir(&net).unwrap();
        assert_eq!(offline(sys, false), Err("net"));
        fs::remove_dir(net).unwrap();
    }
    for path in [
        "firmware/devicetree/base/soc@0/remoteproc@4080000/status",
        "firmware/devicetree/base/soc@0/ipa@1e40000/status",
        "firmware/devicetree/base/soc@0/wifi@18800000/status",
        "firmware/devicetree/base/reserved-memory/removed-region@88f00000/reg",
        "firmware/devicetree/base/reserved-memory/rmtfs-region@f5b00000/qcom,use-guard-pages",
        "class/rmtfs/qcom_rmtfs_mem1/size",
        "class/rmtfs/qcom_rmtfs_mem1/phys_addr",
    ] {
        let data = fs::read(path).unwrap();
        fs::remove_file(path).unwrap();
        assert!(offline(sys, false).is_err());
        fs::write(path, b"okay\0").unwrap();
        assert!(offline(sys, false).is_err());
        fs::write(path, data).unwrap();
    }
    assert_eq!(offline(sys, false), Ok(()));
}

#[test]
fn requires_netlink_groups_and_missing_device() {
    let valid = b"genl 0\ngenl 0\njoin 0\njoin 0\nindex 19\naddress 19\n";
    assert!(no_phy_report(valid));
    for i in 0..valid.len() {
        let mut altered = *valid;
        altered[i] ^= 1;
        assert!(!no_phy_report(&altered));
        assert!(!no_phy_report(&valid[..i]));
    }
}

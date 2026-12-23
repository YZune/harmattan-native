// SPDX-License-Identifier: GPL-2.0-or-later
//! Narrow substitute for PR1.3's board-specific 50_ipv4_network_setup hook.
//! The original udhcpc negotiates the lease. The RAM desktop has no
//! dnsmasq or cellular route. Accept only numeric fields for wlan0.
#![forbid(unsafe_code)]

use std::{
    env, fs,
    net::Ipv4Addr,
    process::{Command, ExitCode, Stdio},
};

const RESOLV: &str = "/var/run/resolv.conf.wlan0";
const LEASE: &str = "/var/run/dhcp-params.conf";

struct Lease {
    addr: Ipv4Addr,
    mask: Ipv4Addr,
    gateway: Ipv4Addr,
    resolv: String,
}

fn unicast(value: &str) -> Option<Ipv4Addr> {
    let addr = value.parse::<Ipv4Addr>().ok()?;
    (!matches!(addr.octets()[0], 0 | 127 | 224..=255) && !addr.is_link_local()).then_some(addr)
}

fn parse(ip: &str, subnet: &str, routers: &str, dns: &str) -> Option<Lease> {
    let addr = unicast(ip)?;
    let mask = subnet.parse::<Ipv4Addr>().ok()?;
    let bits = u32::from(mask);
    if !(1..=30).contains(&bits.leading_ones()) || bits.leading_ones() != bits.count_ones() {
        return None;
    }
    let gateway = unicast(routers.split_ascii_whitespace().next()?)?;
    let host = |a| ![0, !bits].contains(&(u32::from(a) & !bits));
    if addr == gateway
        || !host(addr)
        || !host(gateway)
        || (u32::from(addr) ^ u32::from(gateway)) & bits != 0
    {
        return None;
    }
    let mut resolv = String::new();
    for server in dns.split_ascii_whitespace().take(3) {
        resolv.push_str(&format!("nameserver {}\n", unicast(server)?));
    }
    Some(Lease {
        addr,
        mask,
        gateway,
        resolv,
    })
}

fn run(file: &str, args: &[&str]) -> Option<()> {
    Command::new(file)
        .args(args)
        .env_clear()
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .ok()?
        .success()
        .then_some(())
}

fn notify(state: &str) -> Option<()> {
    run(
        "/usr/bin/dbus-send",
        &[
            "--system",
            "--type=signal",
            "--dest=com.nokia.icd",
            "/com/nokia/icd/autoconf",
            "com.nokia.icd.autoconf.autoconf_changed",
            "string:wlan0",
            "string:DHCP",
            state,
        ],
    )
}

fn route_exists(table: &str, gateway: Ipv4Addr) -> bool {
    table.lines().any(|line| {
        let fields: Vec<_> = line.split_ascii_whitespace().collect();
        fields.len() >= 8
            && fields[0] == "wlan0"
            && fields[1] == "00000000"
            && fields[7] == "00000000"
            && u32::from_str_radix(fields[2], 16) == Ok(u32::from_le_bytes(gateway.octets()))
            && u32::from_str_radix(fields[3], 16).is_ok_and(|f| f & 3 == 3)
    })
}

fn apply() -> Option<()> {
    if env::var("interface").ok()? != "wlan0" || env::args_os().count() != 2 {
        return None;
    }
    let action = env::args_os().nth(1)?;
    let field = |key| env::var(key).unwrap_or_default();
    if action == "deconfig" {
        fs::write(LEASE, []).ok()?;
        fs::write(RESOLV, []).ok()?;
        run("/bin/busybox", &["ifconfig", "wlan0", "0.0.0.0"])?;
        return notify("string:DISCONNECTED");
    }
    if (action != "bound" && action != "renew")
        || fs::read_to_string("/sys/class/net/wlan0/carrier")
            .ok()?
            .trim()
            != "1"
    {
        return None;
    }
    let lease = parse(
        &field("ip"),
        &field("subnet"),
        &field("router"),
        &field("dns"),
    )?;
    let gateway = lease.gateway.to_string();
    let addr = lease.addr.to_string();
    let mask = lease.mask.to_string();
    let route = || {
        route_exists(
            &fs::read_to_string("/proc/net/route").unwrap_or_default(),
            lease.gateway,
        )
    };
    fs::write(LEASE, []).ok()?;
    run(
        "/bin/busybox",
        &["ifconfig", "wlan0", &addr, "netmask", &mask],
    )?;
    if !route() {
        run(
            "/bin/busybox",
            &["route", "add", "default", "gw", &gateway, "dev", "wlan0"],
        )?;
    }
    if !route() {
        return None;
    }
    fs::write(RESOLV, lease.resolv).ok()?;
    fs::write(LEASE, format!("wlan0 {addr} {gateway} {mask}\n")).ok()?;
    notify("string:CONNECTED")
}

fn main() -> ExitCode {
    if apply().is_some() {
        ExitCode::SUCCESS
    } else {
        ExitCode::FAILURE
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn valid_local_lease_and_gateway() {
        let lease = parse(
            "192.0.2.11",
            "255.255.255.0",
            "192.0.2.1 ",
            "192.0.2.53 192.0.2.54",
        )
        .unwrap();
        assert_eq!(
            lease.resolv,
            "nameserver 192.0.2.53\nnameserver 192.0.2.54\n"
        );
        let row = "wlan0 00000000 010200C0 0003 0 0 0 00000000 0 0 0";
        assert!(route_exists(row, lease.gateway));
        for (a, b) in [
            ("wlan0", "rmnet_ipa0"),
            ("010200C0", "020200C0"),
            ("0003", "0001"),
            ("00000000", "00FFFFFF"),
        ] {
            assert!(!route_exists(&row.replace(a, b), lease.gateway));
        }
    }
    #[test]
    fn reject_nonlocal_gateway_and_malformed_lease() {
        for gateway in [
            "192.0.2.0",
            "192.0.2.255",
            "192.0.2.8",
            "203.0.113.1",
            "0.0.0.0",
            "bad",
        ] {
            assert!(parse("192.0.2.8", "255.255.255.0", gateway, "").is_none());
        }
        for mask in ["0.0.0.0", "255.0.255.0", "255.255.255.255"] {
            assert!(parse("192.0.2.8", mask, "192.0.2.1", "").is_none());
        }
        assert!(
            parse(
                "192.0.2.8",
                "255.255.255.0",
                "192.0.2.1",
                "192.0.2.3\nsearch"
            )
            .is_none()
        );
    }
}

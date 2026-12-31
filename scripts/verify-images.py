#!/usr/bin/env python3
"""Reject missing, oversized or incomplete NX30 Pro 112 MiB build outputs."""
import struct
import sys
from pathlib import Path

DEVICE = "h3c_magic-nx30-pro-112m"
UBI_SIZE = 112 * 1024 * 1024
PEB_SIZE = 128 * 1024
LEB_SIZE = PEB_SIZE - 2 * 2048
# Reserve 26 PEBs for UBI metadata, environment volumes and bad blocks,
# plus 64 LEBs (7.75 MiB) for writable rootfs_data. This is a build budget,
# not a guarantee for NAND with more bad blocks than the reserve allows.
FIT_LIMIT = (UBI_SIZE // PEB_SIZE - 26 - 64) * LEB_SIZE
REQUIRED = {"kmod-mt_wifi", "mtwifi-cfg-ucode", "luci-app-mtwifi-cfg",
            "luci-app-nikki", "nikki"}
FORBIDDEN = {"kmod-mt7915e", "mt7981-wo-firmware"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def one(directory, pattern):
    matches = list(directory.glob(pattern))
    require(len(matches) == 1, f"expected one {pattern}, found {len(matches)}")
    require(matches[0].is_file(), f"not a regular file: {matches[0]}")
    return matches[0]


def verify_fit(path, limit):
    size = path.stat().st_size
    require(40 <= size <= limit, f"{path.name}: {size} bytes; allowed 40..{limit}")
    with path.open("rb") as image:
        header = image.read(40)
    magic, total = struct.unpack_from(">II", header)
    require(magic == 0xD00DFEED and 40 <= total <= size,
            f"{path.name}: invalid FIT header")
    print(f"{path.name}: {size} bytes (limit {limit})")


def verify(directory):
    manifest = one(directory, "*.manifest")
    packages = {line.split()[0] for line in manifest.read_text().splitlines() if line.strip()}
    require(not REQUIRED - packages, f"missing packages: {sorted(REQUIRED - packages)}")
    require(packages & {"mihomo", "mihomo-meta"}, "missing mihomo/mihomo-meta core")
    require(not FORBIDDEN & packages, f"conflicting WiFi packages: {sorted(FORBIDDEN & packages)}")
    verify_fit(one(directory, f"*-{DEVICE}-squashfs-sysupgrade.itb"), FIT_LIMIT)
    # Recovery runs in RAM; the flash overlay reserve does not apply to it.
    verify_fit(one(directory, f"*-{DEVICE}-initramfs-recovery.itb"), UBI_SIZE)
    print(f"PASS: required packages and images present; sysupgrade budget {FIT_LIMIT} bytes")


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "usage: verify-images.py <firmware-directory>")
        verify(Path(sys.argv[1]))
    except (ValueError, OSError, struct.error) as exc:
        sys.exit(f"Firmware verification failed: {exc}")

#!/usr/bin/env python3
"""Fail closed unless the NX30 Pro source selection and FIT payloads match upstream layout."""
import hashlib
import json
import re
import shutil
import struct
import sys
from pathlib import Path

BOARD = b'h3c,magic-nx30-pro'
PROFILE = 'h3c_magic-nx30-pro'
LAYOUT = {
    'BL2': (0, 0x100000),
    'u-boot-env': (0x100000, 0x80000),
    'Factory': (0x180000, 0x200000),
    'FIP': (0x380000, 0x200000),
    'ubi': (0x580000, 0x4000000),
    'pdt_data': (0x4580000, 0x600000),
    'pdt_data_1': (0x4b80000, 0x600000),
    'exp': (0x5180000, 0x100000),
    'plugin': (0x5280000, 0x2580000),
}
READ_ONLY = {'BL2', 'Factory', 'FIP', 'pdt_data', 'pdt_data_1', 'exp', 'plugin'}
LEB = 126976
TOTAL_PEB = 512  # 64 MiB ubi
# Physical UBI budget: leave 26 PEB for UBI overhead/bad-block reserve and
# 64 PEB for writable rootfs_data. This is independent of PARTSIZE, which
# is intentionally left at the upstream template default.
FIT_LIMIT = (TOTAL_PEB - 26 - 64) * LEB
REQUIRED = {'kmod-mt_wifi', 'mtwifi-cfg-ucode', 'luci-app-mtwifi-cfg',
            'tailscale', 'luci-app-tailscale-community',
            'luci-i18n-tailscale-community-zh-cn'}
FORBIDDEN = {'kmod-mt7915e', 'mt7981-wo-firmware'}
REMOVED = {'ttyd', 'luci-app-ttyd', 'luci-i18n-ttyd-zh-cn',
           'luci-app-nikki', 'luci-i18n-nikki-zh-cn', 'nikki', 'mihomo', 'mihomo-meta',
           'ip-full', 'curl', 'yq'}
# These are upstream template defaults, not local increments: filogic target.mk
# adds hnat-detect, whose Makefile explicitly depends on kmod-dummy.
TEMPLATE_DEPS = {'hnat-detect', 'kmod-dummy'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def source_check(source):
    """Static check before compilation: upstream DTS, device definition and .config."""
    dts = source / 'target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro.dts'
    require(dts.is_file(), f'missing upstream DTS: {dts}')
    text = dts.read_text()
    pattern = re.compile(
        r'(?:[A-Za-z0-9_]+:\s*)?partition@[0-9a-f]+\s*\{\s*'
        r'label = "([^"]+)";\s*reg = <(0x[0-9a-f]+)\s+(0x[0-9a-f]+)>;([^}]*)', re.S)
    parts = {}
    for label, off, size, tail in pattern.findall(text):
        parts[label] = (int(off, 16), int(size, 16))
        if label in READ_ONLY:
            require('read-only;' in tail, f'{label} is not read-only in source DTS')
    require(parts == LAYOUT, f'source DTS layout mismatch: {parts}')
    require('model = "H3C Magic NX30 Pro";' in text, 'source DTS model is not upstream model')
    require('compatible = "h3c,magic-nx30-pro", "mediatek,mt7981";' in text,
            'source DTS compatible mismatch')
    require('compatible = "linux,ubi";' in text and 'volname = "fit";' in text,
            'source DTS missing UBI fit volume')

    mk = (source / 'target/linux/mediatek/image/filogic.mk').read_text()
    device = re.search(r'^define Device/h3c_magic-nx30-pro\n(.*?)^endef$', mk, re.M | re.S)
    require(device is not None,
            'upstream h3c_magic-nx30-pro device definition missing')
    definition = device.group(1)
    require(re.search(r'^\s*DEVICE_DTS\s*:=\s*mt7981b-h3c-magic-nx30-pro\s*$', definition, re.M),
            'wrong upstream device DTS')
    require(re.search(r'^\s*IMAGE_SIZE\s*:=\s*65536k\s*$', definition, re.M),
            'NX30 Pro IMAGE_SIZE is not 65536k')
    require('define Device/h3c_magic-nx30-pro-64m' not in mk, 'custom 64M device injection present')
    require(not (source / 'target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro-64m.dts').exists(),
            'custom 64M DTS injection present')

    cfg = (source / '.config').read_text()
    require(re.search(r'^CONFIG_TARGET_MULTI_PROFILE=y$', cfg, re.M) is not None,
            'CONFIG_TARGET_MULTI_PROFILE is not enabled')
    selected = re.findall(r'^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_(\S+)=y$', cfg, re.M)
    require(selected == [PROFILE], f'expected only {PROFILE} selected, got {selected}')
    require('h3c_magic-nx30-pro-64m' not in cfg, 'custom 64M profile still present in .config')
    for pkg in sorted(REQUIRED | TEMPLATE_DEPS):
        require(re.search(rf'^CONFIG_PACKAGE_{re.escape(pkg)}=y$', cfg, re.M) is not None,
                f'required package not enabled in .config: {pkg}')
    for pkg in sorted(FORBIDDEN | REMOVED):
        require(re.search(rf'^CONFIG_PACKAGE_{re.escape(pkg)}=[ym]$', cfg, re.M) is None,
                f'forbidden package enabled in .config: {pkg}')

    partsize = re.search(r'^CONFIG_TARGET_ROOTFS_PARTSIZE=(\d+)$', cfg, re.M)
    partsize_text = f'{partsize.group(1)} MiB' if partsize else 'unset (upstream Kconfig default)'
    print(f'source layout OK: {len(parts)} partitions; ubi=64MiB; selected={PROFILE}; '
          f'ROOTFS_PARTSIZE={partsize_text}; FIT policy limit={FIT_LIMIT} bytes')
    for label in ('BL2', 'u-boot-env', 'Factory', 'FIP', 'ubi', 'pdt_data', 'pdt_data_1', 'exp', 'plugin'):
        off, size = LAYOUT[label]
        print(f'  {label:12s} 0x{off:07x} + 0x{size:07x}')


def word(data, pos):
    return struct.unpack_from('>I', data, pos)[0]


def tree(data):
    require(word(data, 0) == 0xd00dfeed, 'missing FDT magic')
    total, pos, strings = struct.unpack_from('>III', data, 4)
    require(40 <= pos < total <= len(data) and strings <= total, 'invalid FDT header bounds')
    nodes, stack = {}, []
    while pos < total:
        token = word(data, pos)
        pos += 4
        if token == 1:
            end = data.index(0, pos, total)
            stack.append(data[pos:end].decode())
            pos = (end + 4) & ~3
            nodes['/'.join(stack)] = {}
        elif token == 2:
            stack.pop()
        elif token == 3:
            n, offset = struct.unpack_from('>II', data, pos)
            pos += 8
            start = strings + offset
            key = data[start:data.index(0, start, total)].decode()
            require(pos + n <= total, 'FDT property exceeds bounds')
            nodes['/'.join(stack)][key] = data[pos:pos+n]
            pos = (pos + n + 3) & ~3
        elif token == 9:
            require(not stack, 'unbalanced FDT tree')
            return nodes
        else:
            require(token == 4, 'invalid FDT token')
    raise ValueError('missing FDT end marker')


def verify(path, recovery):
    data = path.read_bytes()
    require(0 < len(data) <= FIT_LIMIT, f'{path.name}: {len(data)} exceeds {FIT_LIMIT}-byte policy limit')
    nodes = tree(data)
    expected = {'kernel', 'flat_dt', 'ramdisk' if recovery else 'filesystem'}
    types = set()
    for name, props in nodes.items():
        if not re.fullmatch(r'/images/[^/]+', name):
            continue
        kind = props['type'].rstrip(b'\0').decode()
        require(kind not in types, f'duplicate {kind} payload')
        types.add(kind)
        if 'data' in props:
            payload = props['data']
        else:
            start = word(props['data-position'], 0) if 'data-position' in props else word(data, 4) + word(props['data-offset'], 0)
            size = word(props['data-size'], 0)
            require(word(data, 4) <= start < start + size <= len(data), f'{name}: payload exceeds FIT bounds')
            payload = data[start:start+size]
        require(payload, f'{name}: empty payload')
        if kind == 'filesystem':
            require(payload.startswith(b'hsqs'), 'rootfs is not SquashFS')
        if kind == 'flat_dt':
            dt = tree(payload)
            require(BOARD in dt['']['compatible'].split(b'\0'), 'wrong device compatible')
            parts = {}
            for k, v in dt.items():
                if '/spi_nand@0/partitions/partition@' in k and 'label' in v:
                    require('reg' in v, f'{k}: missing reg')
                    parts[v['label'].rstrip(b'\0').decode()] = struct.unpack('>II', v['reg'])
            require(len(parts) == len(LAYOUT) and parts == LAYOUT, f'layout mismatch: {parts}')
            for k, v in dt.items():
                if '/spi_nand@0/partitions/partition@' in k and 'label' in v:
                    label = v['label'].rstrip(b'\0').decode()
                    if label in READ_ONLY:
                        require('read-only' in v, f'{label}: not read-only in FIT DTB')
    require(types == expected, f'wrong payload types: {types}')
    if not recovery:
        match = re.search(rb'\{\s*"metadata_version"', data[-65536:])
        require(match is not None, 'missing sysupgrade metadata')
        start = len(data) - min(len(data), 65536) + match.start()
        metadata, _ = json.JSONDecoder().raw_decode(data[start:].decode('utf-8', errors='replace'))
        require(BOARD.decode() in metadata['supported_devices'], 'sysupgrade does not support board')
        require(metadata['version']['board'] == PROFILE, 'wrong image profile')
    report = f'{path.name}: {len(data)} bytes; 64M layout OK; {", ".join(sorted(types))}'
    print(report)
    return report


def one(directory, pattern):
    entries = list(directory.glob(pattern))
    require(len(entries) == 1, f'expected exactly one {pattern}, got {len(entries)}')
    return entries[0]


def images(source, output, config):
    output.mkdir(parents=True)
    manifest = one(source, '*.manifest')
    rows = [line.split() for line in manifest.read_text().splitlines() if line.strip()]
    packages = {row[0] for row in rows}
    required = REQUIRED | TEMPLATE_DEPS
    require(not required - packages, f'missing packages: {sorted(required - packages)}')
    require(not FORBIDDEN & packages, f'conflicting mt76 packages: {sorted(FORBIDDEN & packages)}')
    require(not REMOVED & packages, f'removed packages still present: {sorted(REMOVED & packages)}')
    files = [manifest, *config.iterdir()]
    for name in ('profiles.json', 'config.buildinfo', 'feeds.buildinfo', 'version.buildinfo'):
        if name in ('feeds.buildinfo', 'version.buildinfo') and not (source / name).exists():
            continue
        files.append(one(source, name))
    reports = []
    for ending, recovery in [('initramfs-recovery.itb', True), ('squashfs-sysupgrade.itb', False)]:
        image = one(source, f'*-{PROFILE}-{ending}')
        reports.append(verify(image, recovery))
        files.append(image)
    for file in files:
        shutil.copy2(file, output / file.name)
    (output / 'image-report.txt').write_text('\n'.join(reports) + '\n', encoding='utf-8')
    with (output / 'sha256sums').open('w') as index:
        for file in sorted(output.iterdir()):
            if file.name != 'sha256sums':
                index.write(f'{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n')


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'config':
        source_check(Path(sys.argv[2]))
    elif len(sys.argv) == 5 and sys.argv[1] == 'images':
        images(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        raise ValueError('usage: verify-images.py config <openwrt> | images <bin-dir> <artifact-dir> <verified-config-dir>')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, struct.error, IndexError) as exc:
        sys.exit(f'Firmware verification failed: {exc}')

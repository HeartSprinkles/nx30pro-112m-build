#!/usr/bin/env python3
"""Fail closed unless both FIT payloads match the deployed NX30 Pro layout."""
import hashlib
import json
import re
import shutil
import struct
import sys
from pathlib import Path

BOARD = b'h3c,magic-nx30-pro'
LAYOUT = {'BL2': (0, 0x100000), 'u-boot-env': (0x100000, 0x80000),
          'Factory': (0x180000, 0x200000), 'FIP': (0x380000, 0x200000),
          'ubi': (0x580000, 0x7000000)}
LEB = 126976
# 896 physical blocks minus 26: the observed combined UBI overhead and bad-block reserve.
# Keep 64 further usable blocks (7.75 MiB) for writable data.
FIT_LIMIT = min(104 * 2**20, (896 - 26 - 64) * LEB)


def require(condition, message):
    if not condition:
        raise ValueError(message)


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
            parts = [(v['label'].rstrip(b'\0').decode(), struct.unpack('>II', v['reg']))
                     for k, v in dt.items() if '/spi_nand@0/partitions/partition@' in k and 'label' in v]
            require(len(parts) == len(LAYOUT) and dict(parts) == LAYOUT, f'layout mismatch: {parts}')
    require(types == expected, f'wrong payload types: {types}')
    if not recovery:
        # OpenWrt fwtool JSON is near the end, before its binary trailer/signature.
        match = re.search(rb'\{\s*"metadata_version"', data[-65536:])
        require(match is not None, 'missing sysupgrade metadata')
        start = len(data) - min(len(data), 65536) + match.start()
        metadata, _ = json.JSONDecoder().raw_decode(data[start:].decode('utf-8', errors='replace'))
        require(BOARD.decode() in metadata['supported_devices'], 'sysupgrade does not support board')
        require(metadata['version']['board'] == 'h3c_magic-nx30-pro-112m', 'wrong image profile')
    print(f'{path.name}: {len(data)} bytes; layout OK; {", ".join(sorted(types))}')


def one(directory, pattern):
    entries = list(directory.glob(pattern))
    require(len(entries) == 1, f'expected exactly one {pattern}, got {len(entries)}')
    return entries[0]


def main():
    source, output, config = map(Path, sys.argv[1:])
    output.mkdir()
    manifest = one(source, '*.manifest')
    rows = [line.split() for line in manifest.read_text().splitlines() if line.strip()]
    packages = {row[0] for row in rows}
    policy = Path(__file__).resolve().parent.parent / 'configs/required-packages.txt'
    required = set(policy.read_text().split())
    require(not required - packages, f'missing packages: {sorted(required - packages)}')
    require(not {'ttyd', 'luci-app-ttyd'} & packages, 'ttyd package was not removed')
    require(not {'kmod-mt7915e', 'mt7981-wo-firmware'} & packages, 'conflicting mt76 packages')
    files = [manifest, *config.iterdir()]
    for name in ('profiles.json', 'config.buildinfo'):
        files.append(one(source, name))
    for ending, recovery in [('initramfs-recovery.itb', True), ('squashfs-sysupgrade.itb', False)]:
        image = one(source, f'*-h3c_magic-nx30-pro-112m-{ending}')
        verify(image, recovery)
        files.append(image)
    for file in files:
        shutil.copy2(file, output / file.name)
    with (output / 'sha256sums').open('w') as index:
        for file in sorted(output.iterdir()):
            if file.name != 'sha256sums':
                index.write(f'{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, struct.error, IndexError) as exc:
        sys.exit(f'Firmware verification failed: {exc}')

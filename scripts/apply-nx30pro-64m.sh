#!/bin/bash
#
# 把 NX30 Pro 上游 64M 分区布局应用到 ImmortalWrt 源码树
#   - 安装 64M DTS（ubi 0x4000000 + pdt_data/pdt_data_1/exp/plugin）
#   - 追加独立设备 h3c_magic-nx30-pro-64m
#   - 只校验上游仍从 pdt_data_1 读取 MAC，不再改 02_network
#
# 用法: bash scripts/apply-nx30pro-64m.sh <源码目录>
#
set -euo pipefail

TOP="${1:-openwrt}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV="h3c_magic-nx30-pro-64m"
DTS="mt7981b-h3c-magic-nx30-pro-64m.dts"

if [ ! -d "$TOP/target/linux/mediatek" ]; then
	echo "ERROR: '$TOP' 不是一个 ImmortalWrt 源码树" >&2
	exit 1
fi

echo "==> [1/3] 安装 64M DTS"
install -m 0644 "$SRC/dts/$DTS" "$TOP/target/linux/mediatek/dts/$DTS"

echo "==> [2/3] 注册新设备 $DEV"
FILOGIC_MK="$TOP/target/linux/mediatek/image/filogic.mk"
if grep -q "Device/$DEV" "$FILOGIC_MK"; then
	echo "    已存在，跳过"
else
	printf '\n' >> "$FILOGIC_MK"
	cat "$SRC/device/$DEV.mk" >> "$FILOGIC_MK"
fi

echo "==> [3/3] 校验上游仍从 pdt_data_1 读取 MAC（不修改 02_network）"
NET="$TOP/target/linux/mediatek/filogic/base-files/etc/board.d/02_network"
if [ ! -f "$NET" ]; then
	echo "ERROR: 找不到 $NET，无法确认上游 MAC 实现" >&2
	exit 1
fi
python3 - "$NET" <<'PYMAC'
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8")
expected = "wan_mac=$(mtd_get_mac_ascii pdt_data_1 ethaddr)"
if text.count(expected) != 1:
    print("ERROR: 上游 MAC 实现变化，需人工审查后再构建", file=sys.stderr)
    sys.exit(1)
print("已确认上游仍从 pdt_data_1 读取 MAC；未添加未经实机验证的 Factory/U-Boot 回退。")
print("注意：原 pdt_data_1 已被 112M UBI 覆盖；恢复分区表不会找回原始 MAC。")
PYMAC

echo "==> 完成（64M 布局）"

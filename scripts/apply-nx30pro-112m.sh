#!/bin/bash
#
# 把 112M 大分区支持应用到 OpenWrt/ImmortalWrt 源码树
#
# 用法: bash scripts/apply-nx30pro-112m.sh <源码目录>
#
set -euo pipefail

TOP="${1:-openwrt}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -d "$TOP/target/linux/mediatek" ]; then
	echo "ERROR: '$TOP' 不是一个 ImmortalWrt 源码树" >&2
	exit 1
fi

echo "==> [1/3] 安装 112M DTS"
install -m 0644 "$SRC/dts/mt7981b-h3c-magic-nx30-pro-112m.dts" \
	"$TOP/target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro-112m.dts"

echo "==> [2/3] 注册新设备 h3c_magic-nx30-pro-112m"
FILOGIC_MK="$TOP/target/linux/mediatek/image/filogic.mk"
if grep -q 'Device/h3c_magic-nx30-pro-112m' "$FILOGIC_MK"; then
	echo "    已存在，跳过"
else
	printf '\n' >> "$FILOGIC_MK"
	cat "$SRC/device/h3c_magic-nx30-pro-112m.mk" >> "$FILOGIC_MK"
fi

echo "==> [3/3] 检查 MAC 获取源补丁上下文"
# 112M layout removes pdt_data_1, which upstream uses for the original MAC.
# Factory contains Wi-Fi calibration data; this project has not verified an
# ethaddr encoding in Factory or U-Boot env. Do not invent an unverified fallback.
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
print("刷机前必须记录原机 MAC，并备份整片 Flash。")
PYMAC
echo "==> 完成"

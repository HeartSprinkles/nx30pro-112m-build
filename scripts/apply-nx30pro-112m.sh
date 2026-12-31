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

echo "==> [3/3] 安装经过校验的 MAC 读取函数"
BASE="$TOP/target/linux/mediatek/filogic/base-files"
install -D -m 0644 "$SRC/scripts/nx30pro-mac.sh" "$BASE/lib/functions/nx30pro-mac.sh"
python3 - "$BASE/etc/board.d/02_network" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
legacy = ("mtd_get_mac_ascii pdt_data_1 ethaddr 2>/dev/null || "
          "mtd_get_mac_ascii Factory ethaddr 2>/dev/null || "
          "fw_printenv -n ethaddr 2>/dev/null")
text = text.replace(legacy, "mtd_get_mac_ascii pdt_data_1 ethaddr")
old = '''		wan_mac=$(mtd_get_mac_ascii pdt_data_1 ethaddr)
		lan_mac=$(macaddr_add "$wan_mac" 1)
		label_mac=$wan_mac
'''
new = '''		. /lib/functions/nx30pro-mac.sh
		wan_mac=$(nx30pro_get_mac) || wan_mac=
		lan_mac=
		if [ -n "$wan_mac" ]; then
			lan_mac=$(macaddr_add "$wan_mac" 1)
		fi
		label_mac=$wan_mac
'''
if new in text:
    print("    MAC patch already applied")
elif text.count(old) != 1:
    sys.exit("ERROR: upstream NX30 Pro MAC stanza changed; refusing to skip the patch")
else:
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
    print("    MAC patch applied")
PY

echo "==> 完成"

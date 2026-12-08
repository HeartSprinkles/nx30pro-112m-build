#!/bin/bash
#
# 用源码自带的 defconfig/mt7981-ax3000.config 生成 .config
#   1) 以模板为基准（保留它的全部软件包 / 工具链 / DEVEL 等设置）
#   2) 只把设备列表裁到我们这一个
#   3) 叠加 configs/nx30pro-112m.config（主题、Honk 等增量）
#   4) make defconfig 并输出校验信息
#
# 用法: bash scripts/configure.sh <openwrt 源码目录>
#
set -euo pipefail

TOP="${1:-openwrt}"
DEV="${DEVICE:-h3c_magic-nx30-pro-112m}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$TOP"

if [ ! -f defconfig/mt7981-ax3000.config ]; then
	echo "ERROR: 找不到 defconfig/mt7981-ax3000.config" >&2
	exit 1
fi

echo "==> [1/4] 以模板为基准"
cp defconfig/mt7981-ax3000.config .config

echo "==> [2/4] 裁设备列表（只留 ${DEV}）"
before=$(grep -c '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_' .config || true)
sed -i '/^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_/d' .config
sed -i '/^CONFIG_TARGET_DEVICE_PACKAGES_mediatek_filogic_DEVICE_/d' .config
echo "    移除设备条目 ${before} 条"
echo "CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_${DEV}=y" >> .config

echo "==> [3/4] 叠加增量配置"
while IFS= read -r line; do
  if [[ $line =~ ^(CONFIG_[A-Za-z0-9_-]+)= ]]; then
    key=${BASH_REMATCH[1]}
  elif [[ $line =~ ^'# '(CONFIG_[A-Za-z0-9_-]+)' is not set'$ ]]; then
    key=${BASH_REMATCH[1]}
  else
    continue
  fi
  sed -i "/^${key}=/d; /^# ${key} is not set$/d" .config
  printf '%s\n' "$line" >> .config
done < "$SRC/configs/nx30pro-112m.config"

echo "==> [4/4] make defconfig"
make defconfig

echo
echo "================= 配置结果 =================="
echo "--- 目标 / 设备 ---"
grep -E '^CONFIG_TARGET_(mediatek|mediatek_filogic)=' .config || true
if grep -q '^CONFIG_TARGET_MULTI_PROFILE=y' .config; then
	echo "MULTI_PROFILE 模式：无 CONFIG_TARGET_PROFILE，改用设备符号校验"
else
	grep -E '^CONFIG_TARGET_PROFILE=' .config || echo "!! CONFIG_TARGET_PROFILE 缺失"
fi
echo "设备条目数: $(grep -c '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y' .config || true)"
grep -E '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y' .config || true
echo "--- 工具链 / 开发选项（按模板保留）---"
grep -E '^CONFIG_(DEVEL|TOOLCHAINOPTS|TARGET_MULTI_PROFILE)=' .config || true
echo "--- WiFi（MTK 闭源 mt_wifi，模板已统一开启）---"
grep -E '^CONFIG_PACKAGE_(kmod-mt_wifi|mtwifi-cfg|mtwifi-cfg-ucode|luci-app-mtwifi-cfg)=|^CONFIG_MTK_(CHIP_MT7981|MT_WIFI|WARP_V2)=|^CONFIG_MTK_MT_WIFI_DRIVER_VERSION' .config || echo "（无）"
echo "--- 主题 / 代理 ---"
grep -E '^CONFIG_PACKAGE_(honk|luci-app-honk|v2ray-geoip|v2ray-geosite|kmod-veth|kmod-sched-bpf|kmod-nft-queue|kmod-sched-core|kmod-nfnetlink-queue)=' .config || true
grep -E '^CONFIG_KERNEL_DEBUG_INFO_BTF=' .config || true
echo "--- 编译缓存 ---"
grep -E '^CONFIG_CCACHE=' .config || true
echo "============================================="

# ---------------- 硬性校验（不通过就退出非 0）----------------
echo
echo "==> 校验"
rc=0
if grep -q '^CONFIG_TARGET_MULTI_PROFILE=y' .config; then
	grep -qx "CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_${DEV}=y" .config \
		|| { echo "::error::多 profile 模式下未选中 ${DEV}"; rc=1; }
else
	grep -qx "CONFIG_TARGET_PROFILE=\"DEVICE_${DEV}\"" .config \
		|| { echo "::error::TARGET_PROFILE 不是 ${DEV}"; rc=1; }
fi

n=$(grep -c '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y' .config || true)
[ "$n" = "1" ] || { echo "::error::设备条目应为 1 个，实际 ${n} 个（裁剪失效？）"; rc=1; }

while IFS= read -r package; do
  grep -Fxq "CONFIG_PACKAGE_${package}=y" .config || {
    echo "::error::必需包未进入最终配置: $package"
    rc=1
  }
done < "$SRC/configs/required-packages.txt"
grep -Fxq 'CONFIG_KERNEL_DEBUG_INFO_BTF=y' .config \
  || { echo '::error::Honk CO-RE requires kernel BTF'; rc=1; }
grep -q '^CONFIG_MTK_CHIP_MT7981=y' .config \
	|| { echo "::error::CONFIG_MTK_CHIP_MT7981 未置位，mt_wifi 会编错芯片版本"; rc=1; }

# 反向检查：mt76 与闭源驱动抢同一个硬件，不能共存
if grep -qE '^CONFIG_PACKAGE_kmod-mt7915e=y|^CONFIG_MODULE_DEFAULT_kmod-mt7915e=y|^CONFIG_PACKAGE_mt7981-wo-firmware=y' .config; then
	echo "::error::检测到开源 mt76（kmod-mt7915e / mt7981-wo-firmware）与闭源驱动共存"
	echo "          二者会抢同一块 WiFi 硬件，请从 DEVICE_PACKAGES 里去掉"
	rc=1
else
	echo "WiFi 驱动: kmod-mt_wifi（闭源，无 mt76 冲突）"
fi

if [ "$rc" != "0" ]; then
	echo
	echo "--- 诊断 ---"
	grep -E 'h3c|honk|v2ray-geo|mt79|wpad' .config || true
	exit 1
fi

echo "✅ 配置校验通过"

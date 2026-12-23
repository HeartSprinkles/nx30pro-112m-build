#!/bin/bash
#
# 用源码自带的 defconfig/mt7981-ax3000.config 生成 .config
#   1) 以模板为唯一基线，不注入任何自定义设备或设备树
#   2) 删除模板里其他设备的编译选项，只保留本机 h3c_magic-nx30-pro
#   3) 叠加 configs/nx30pro-64m.config（Tailscale 三包 + CCACHE）
#   4) make defconfig，并校验设备、软件包与上游分区布局
#
# 用法: bash scripts/configure.sh <openwrt 源码目录>
#
set -euo pipefail

TOP="${1:-openwrt}"
DEV="h3c_magic-nx30-pro"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Keep an absolute path for the post-defconfig checks below; after `cd "$TOP"`
# a relative TOP would otherwise be resolved twice (openwrt/openwrt/...).
TOP="$(cd "$TOP" && pwd)"
cd "$TOP"

if [ ! -f defconfig/mt7981-ax3000.config ]; then
	echo "ERROR: 找不到 defconfig/mt7981-ax3000.config" >&2
	exit 1
fi

echo "==> [1/4] 以模板为基线"
cp defconfig/mt7981-ax3000.config .config

echo "==> [2/4] 删除其他设备条目，只保留本机 ${DEV}"
before=$(grep -c '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_' .config || true)
sed -i '/^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_/d' .config
sed -i '/^CONFIG_TARGET_DEVICE_PACKAGES_mediatek_filogic_DEVICE_/d' .config
echo "    移除模板设备条目 ${before} 条"
echo "CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_${DEV}=y" >> .config

echo "==> [3/4] 叠加增量配置"
cat "$SRC/configs/nx30pro-64m.config" >> .config

echo "==> [4/4] make defconfig"
make defconfig

echo
echo "================= 配置结果 =================="
echo "--- 目标 / 设备 ---"
grep -E '^CONFIG_TARGET_(mediatek|mediatek_filogic|MULTI_PROFILE)=' .config || true
if grep -q '^CONFIG_TARGET_MULTI_PROFILE=y' .config; then
	echo "MULTI_PROFILE 模式：无 CONFIG_TARGET_PROFILE，使用设备符号校验"
else
	grep -E '^CONFIG_TARGET_PROFILE=' .config || echo "!! CONFIG_TARGET_PROFILE 缺失"
fi
echo "设备条目数: $(grep -c '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y' .config || true)"
grep -E '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y' .config || true
echo "--- 工具链 / 开发选项（按模板保留）---"
grep -E '^CONFIG_(DEVEL|TOOLCHAINOPTS|TARGET_MULTI_PROFILE)=' .config || true
echo "--- WiFi（MTK 闭源 mt_wifi，模板已统一开启）---"
grep -E '^CONFIG_PACKAGE_(kmod-mt_wifi|mtwifi-cfg|mtwifi-cfg-ucode|luci-app-mtwifi-cfg)=|^CONFIG_MTK_(CHIP_MT7981|MT_WIFI|WARP_V2)=|^CONFIG_MTK_MT_WIFI_DRIVER_VERSION' .config || echo "（无）"
echo "--- Tailscale ---"
grep -E '^CONFIG_PACKAGE_(tailscale|luci-app-tailscale-community|luci-i18n-tailscale-community-zh-cn)=' .config || true
echo "--- 编译缓存 ---"
grep -E '^CONFIG_CCACHE=' .config || true
echo "--- 根文件系统大小（不强制覆盖模板）---"
grep -E '^CONFIG_TARGET_ROOTFS_PARTSIZE=' .config || echo "CONFIG_TARGET_ROOTFS_PARTSIZE 未设置（使用上游 Kconfig 默认）"
echo "============================================="

# ---------------- 硬性校验（不通过就退出非 0）----------------
echo
echo "==> 校验"
rc=0

if ! grep -qx 'CONFIG_TARGET_MULTI_PROFILE=y' .config; then
	echo "::error::模板应处于 MULTI_PROFILE 模式"
	rc=1
fi

# 最终必须恰好选中本机 h3c_magic-nx30-pro 一个设备。
selected=$(grep '^CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_.*=y$' .config || true)
expected="CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_${DEV}=y"
if [ "$selected" != "$expected" ]; then
	echo "::error::最终设备条目应只有 ${DEV}，实际为："
	printf '%s\n' "${selected:-（无）}"
	rc=1
else
	echo "设备条目唯一：${DEV}"
fi

# Tailscale 三包必须被选中。
for pkg in tailscale luci-app-tailscale-community luci-i18n-tailscale-community-zh-cn; do
	grep -qx "CONFIG_PACKAGE_${pkg}=y" .config \
		|| { echo "::error::${pkg} 未被选中"; rc=1; }
done

# 已删除的 ttyd / nikki 系及其本地增量依赖不得重新进入 .config。
for pkg in ttyd luci-app-ttyd luci-i18n-ttyd-zh-cn \
	luci-app-nikki luci-i18n-nikki-zh-cn nikki mihomo mihomo-meta \
	ip-full curl yq; do
	if grep -qE "^CONFIG_PACKAGE_${pkg}=[ym]$" .config; then
		echo "::error::已删除软件包 ${pkg} 仍被选中"
		rc=1
	fi
done

# kmod-dummy 不是本地增量：上游 target/linux/mediatek/filogic/target.mk 的
# DEFAULT_PACKAGES 含 hnat-detect，而 hnat-detect 显式依赖 kmod-dummy。
# 保留模板默认的 HNAT 检测链路，不能把它误当成 nikki 专属依赖删除。
for pkg in hnat-detect kmod-dummy; do
	grep -qx "CONFIG_PACKAGE_${pkg}=y" .config \
		|| { echo "::error::模板默认依赖 ${pkg} 未被选中"; rc=1; }
done

# WiFi：本树用的是 MTK 闭源 mt_wifi（mtk-openwrt-feeds），不是开源 mt76。
grep -qx 'CONFIG_PACKAGE_kmod-mt_wifi=y' .config \
	|| { echo "::error::闭源 WiFi 驱动 kmod-mt_wifi 未启用"; rc=1; }
grep -qx 'CONFIG_PACKAGE_luci-app-mtwifi-cfg=y' .config \
	|| { echo "::error::luci-app-mtwifi-cfg 未启用（LuCI 里会没有无线菜单）"; rc=1; }
grep -q '^CONFIG_MTK_CHIP_MT7981=y' .config \
	|| { echo "::error::CONFIG_MTK_CHIP_MT7981 未置位，mt_wifi 会编错芯片版本"; rc=1; }

if grep -qE '^CONFIG_PACKAGE_kmod-mt7915e=y|^CONFIG_MODULE_DEFAULT_kmod-mt7915e=y|^CONFIG_PACKAGE_mt7981-wo-firmware=y' .config; then
	echo "::error::检测到开源 mt76（kmod-mt7915e / mt7981-wo-firmware）与闭源驱动共存"
	rc=1
else
	echo "WiFi 驱动: kmod-mt_wifi（闭源，无 mt76 冲突）"
fi

# 上游 H3C 64M 分区布局：直接校验源码中的既有设备树，不再注入自定义 DTS。
DTS="$TOP/target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro.dts"
if [ ! -f "$DTS" ]; then
	echo "::error::缺少上游 H3C 设备树 $DTS"
	rc=1
else
	for expected in \
		'label = "ubi";' \
		'reg = <0x0580000 0x4000000>;' \
		'label = "pdt_data";' \
		'reg = <0x4580000 0x0600000>;' \
		'label = "pdt_data_1";' \
		'reg = <0x4b80000 0x0600000>;' \
		'label = "exp";' \
		'reg = <0x5180000 0x0100000>;' \
		'label = "plugin";' \
		'reg = <0x5280000 0x2580000>;'; do
		grep -qF "$expected" "$DTS" || { echo "::error::上游 H3C DTS 缺少: $expected"; rc=1; }
	done
fi

# 上游设备定义保持 65536k，且不得残留自定义 64M 注入。
MK="$TOP/target/linux/mediatek/image/filogic.mk"
if ! grep -q '^define Device/h3c_magic-nx30-pro$' "$MK"; then
	echo "::error::上游 filogic.mk 缺少 h3c_magic-nx30-pro 设备定义"
	rc=1
fi
if grep -q 'h3c_magic-nx30-pro-64m' "$MK" .config; then
	echo "::error::检测到已删除的自定义 64M 设备注入残留"
	rc=1
fi

if [ "$rc" != "0" ]; then
	echo
	echo "--- 诊断 ---"
	grep -E 'h3c|tailscale|PARTSIZE|wpad' .config || true
	exit 1
fi

echo "✅ 配置校验通过"

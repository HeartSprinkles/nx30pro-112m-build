# H3C Magic NX30 Pro · ImmortalWrt 上游模板固件

用 GitHub Actions 手动编译 **H3C 新华三 NX30 Pro** 的 ImmortalWrt 固件。构建直接使用固定源码里的上游 `h3c_magic-nx30-pro` 设备、DTS 与分区布局，不再注入自定义 64M 设备或修改分区表。

> 本 README 描述隔离分支 `revert-64m-layout`。`main` / `switch-to-honk` 未被改写；工作流只构建并上传 artifact，**不创建 Release、不打 tag、不自动发布，也不操作设备**。

## 构建口径

| 项目 | 值 |
| --- | --- |
| 源码 | `chasey-dev/immortalwrt-mt798x-rebase`，固定提交 `974dbf44040bc1cfab57611729da0f231f8e68ae` |
| 基准配置 | 源码 `defconfig/mt7981-ax3000.config` |
| 唯一目标设备 | `h3c_magic-nx30-pro`（OpenWrt U-Boot layout；不构建 `h3c_magic-nx30-pro-mtkuboot`） |
| 设备定义 / DTS | 上游 `target/linux/mediatek/image/filogic.mk` 与 `target/linux/mediatek/dts/mt7981b-h3c-magic-nx30-pro.dts`，不注入自定义文件 |
| 分区布局 | 由上游 DTS 决定：64 MiB `ubi`（含 `fit` 卷）以及 `pdt_data`、`pdt_data_1`、`exp`、`plugin` 四个只读分区 |
| `CONFIG_TARGET_ROOTFS_PARTSIZE` | 不在增量配置中强制赋值；使用上游模板 / Kconfig 默认值，校验脚本只读取并报告最终值 |
| 软件包增量 | 仅启用 `tailscale`、`luci-app-tailscale-community`、`luci-i18n-tailscale-community-zh-cn` 与构建加速 `CONFIG_CCACHE=y`；其余跟随模板 |
| 明确移除 | `ttyd`、`luci-app-ttyd`、`luci-i18n-ttyd-zh-cn`；`luci-app-nikki`、`luci-i18n-nikki-zh-cn`、`nikki`、`mihomo`、`mihomo-meta`；以及本地增量依赖 `ip-full`、`curl`、`yq` |
| 模板默认依赖 | `hnat-detect`（上游 filogic `target.mk` 的 `DEFAULT_PACKAGES`）显式依赖 `kmod-dummy`；两者属于上游模板默认链路，不是 nikki 专属依赖，因此保留并校验，不误删 HNAT 检测工具 |
| WiFi | 保留模板的 MTK 闭源 `mt_wifi` 方案；校验脚本拒绝 `kmod-mt7915e` / `mt7981-wo-firmware` 混入 |
| 触发 | 仅 `workflow_dispatch`；`mode=check` 或 `mode=build` |

`scripts/configure.sh` 从模板 `.config` 开始，先删除全部 `CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_*` 与 `CONFIG_TARGET_DEVICE_PACKAGES_mediatek_filogic_DEVICE_*` 行，再只选择 `h3c_magic-nx30-pro`，叠加 `configs/nx30pro-64m.config` 后执行 `make defconfig`。随后硬校验：唯一设备选择、Tailscale 三包、移除包未回流、WiFi 选择、上游 DTS 分区布局与上游设备定义均符合预期。

## 触发方式

在 GitHub Actions 选择本分支，运行 **NX30 Pro upstream template (check/build, no publish)**：

- `mode=check`（默认）：安装配置依赖，拉取固定源码与 feeds，生成 `.config` 并运行静态校验；上传 `nx30pro-64m-config`（`config-report.txt`、`firmware.config`、增量配置、源码/构建提交）。不编译固件。
- `mode=build`：完整编译，校验并收集镜像后上传 `nx30pro-64m-firmware`（`*-h3c_magic-nx30-pro-initramfs-recovery.itb`、`*-h3c_magic-nx30-pro-squashfs-sysupgrade.itb`、manifest、profiles、构建信息、校验报告与 `sha256sums`）；失败时上传 `nx30pro-64m-build-log`。artifact 保留 30 天。

命令行等价操作：

```bash
gh workflow run build.yml --repo HeartSprinkles/nx30pro-112m-build --ref revert-64m-layout -f mode=check
gh run list --repo HeartSprinkles/nx30pro-112m-build --branch revert-64m-layout --limit 5
gh workflow run build.yml --repo HeartSprinkles/nx30pro-112m-build --ref revert-64m-layout -f mode=build
```

## 校验内容

在已执行 `configure.sh` 的 OpenWrt 源码目录旁运行：

```bash
python3 scripts/verify-images.py config openwrt
python3 scripts/verify-images.py images openwrt/bin/targets/mediatek/filogic artifacts verified-config
```

- 源码 / `.config`：检查上游 DTS 的 model、compatible、只读属性、九段分区与 `ubi` 内的 `fit` 卷；`IMAGE_SIZE := 65536k` 和 `DEVICE_DTS` 必须位于上游 `Device/h3c_magic-nx30-pro` 自己的定义内，其他设备的同名字段不能让错误配置通过；确认没有 `-64m` 自定义注入，且最终只选择 `h3c_magic-nx30-pro` 一个设备。校验不要求 `PARTSIZE=48`，只打印最终值或 `unset (upstream Kconfig default)`。
- 镜像：从 manifest 检查 Tailscale 三包存在、移除包和冲突 mt76 包不存在；解析两个 FIT，校验 payload 类型、SquashFS 魔数、内嵌 DTB 的板型与分区布局、sysupgrade 元数据的板型与 profile；FIT 不得超过按 64 MiB UBI 预算计算的 53,583,872 字节物理上限（为 UBI 开销 / 坏块保留与 `rootfs_data` 留出空间，独立于 `PARTSIZE`）。

## 目录结构

```
.
├── .github/workflows/build.yml       # 手动 check/build；仅 artifact，无发布
├── README.md
├── configs/nx30pro-64m.config        # 仅 Tailscale 三包 + CCACHE 的增量配置
├── scripts/configure.sh              # 模板 → 只裁留一个设备 → 叠加增量 → defconfig → 硬校验
└── scripts/verify-images.py          # 上游源码布局 / .config / FIT / manifest / 容量校验
```

## 上游分区布局（固定源码 974dbf4）

| 偏移 | 大小 | 名称 | 属性 |
| --- | --- | --- | --- |
| `0x0000000` | 1 MiB | BL2 | 只读 |
| `0x0100000` | 512 KiB | u-boot-env | 可写 |
| `0x0180000` | 2 MiB | Factory | 只读 |
| `0x0380000` | 2 MiB | FIP | 只读 |
| `0x0580000` | 64 MiB | ubi | 可写；包含 `fit` 卷与运行期 `rootfs_data` |
| `0x4580000` | 6 MiB | pdt_data | 只读 |
| `0x4b80000` | 6 MiB | pdt_data_1 | 只读 |
| `0x5180000` | 1 MiB | exp | 只读 |
| `0x5280000` | 37.5 MiB | plugin | 只读 |

## 限制

- 本仓库不构建或刷写 BL2 / FIP / U-Boot，也不包含现场刷机步骤；构建产物只作为 artifact 留存。
- 不硬编码 rootfs 分区大小；若上游模板默认值变化，以最终 `.config` 与镜像校验报告为准。UBI 中可写 `rootfs_data` 的实际空间取决于 FIT 大小与 UBI 开销，不是固定的 48 MiB。
- 校验失败时构建应失败，不绕过 `scripts/verify-images.py`。
- 编译缓存恢复和保存使用源码实际的 `openwrt/.ccache`；命令行统计、容量设置与编译使用同一目录。缓存键包含源码提交、runner 系统 / 架构和最终 `.config`，并按编译器内容检查复用条件。
- `image-report.txt` 在生成 `sha256sums` 之前写入，校验和覆盖全部 Artifact 文件。最终配置记录中附带本次 Git feeds 的实际提交；上游 `feeds.buildinfo` / `version.buildinfo` 存在时一并保存。

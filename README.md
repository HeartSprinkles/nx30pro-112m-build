# H3C Magic NX30 Pro · 上游 64M 分区 ImmortalWrt 固件

用 GitHub Actions 手动编译 **H3C 新华三 NX30 Pro** 的 ImmortalWrt 固件，并把分区布局恢复为上游的 **64M UBI + 四个独立只读分区**。

> 本 README 描述隔离分支 `revert-64m-layout`。`main` / `switch-to-honk` 上的旧 112M 布局未被改写；本工作流只构建并上传 artifact，**不创建 Release、不打 tag、不自动发布**。

## ⚠️ 刷机前必读

1. **绝不能把本 64M 镜像用 `sysupgrade` 刷到当前仍在运行 112M 布局的系统。**
   - `sysupgrade` 只替换 UBI 里的 `fit` 卷，不会重写 U-Boot 的 MTD 布局，也不会重建 UBI。
   - 新 FIT 里的 DTS 把 `ubi` 声明为 64M，而现有 UBI 是在 112M 分区上创建的（896 个 LEB）；重启后内核按 64M 挂载时 UBI attach 失败，无法读取 `fit` / 根文件系统，设备会软砖。
   - 正确路径只有：**U-Boot failsafe Web UI → 备份 → 把 U-Boot 布局切到 `default`（64M）→ 擦除 UBI → 写 64M 镜像**。完整步骤见 [64M 回退刷机手册](docs/64m-revert-flash-manual.md)。
2. **恢复分区表不等于恢复数据。** 之前的 112M UBI 已覆盖原 `pdt_data` / `pdt_data_1` / `exp` / `plugin` 区域；`pdt_data_1` 里的原厂 `ethaddr` 取不回来。`02_network` 仍会从 `pdt_data_1` 读 MAC，读不到时 `eth0` / `eth1` 仍是随机 MAC。需要稳定 MAC 请在系统起来后手工设置并保存配置。
3. 本仓库和 Actions **不接触设备**。刷机由用户在现场完成；需要网线接 LAN，并会中断当前 2.4GHz STA 唯一上行。全程不要断电，不要改 `mtd0`–`mtd3`（BL2 / u-boot-env / Factory / FIP）。

## 构建

| 项目 | 值 |
| --- | --- |
| 源码 | `chasey-dev/immortalwrt-mt798x-rebase` 分支 `25.12`，固定提交 `974dbf44040bc1cfab57611729da0f231f8e68ae` |
| 基准配置 | 源码 `defconfig/mt7981-ax3000.config`，只保留一个目标设备 |
| 设备 profile | `h3c_magic-nx30-pro-64m`（独立 profile，避免与上游设备重名） |
| 分区 | `ubi` 64M（`0x4000000`）+ `pdt_data` / `pdt_data_1` / `exp` / `plugin` 四个只读分区 |
| rootfs | `CONFIG_TARGET_ROOTFS_PARTSIZE=48`（MiB）；FIT 上限按 48MiB 与 512 LEB 预算取小，实际以 `check-size` 与校验脚本为准 |
| WiFi | MTK 闭源 `mt_wifi`（mtk-openwrt-feeds），不是开源 mt76 |
| 主题 / 代理 | `luci-theme-argon`、Nikki（`mihomo-meta`） |
| 触发 | 仅 `workflow_dispatch`；`mode=check` 或 `mode=build` |

GitHub Actions 页面选择本分支，运行 **NX30 Pro 64M upstream layout (check/build, no publish)**：

- `mode=check`（默认）：只装配置依赖，注入设备、生成 `.config`、运行静态布局校验，上传 `nx30pro-64m-config`（含 `config-report.txt`、`firmware.config`、`source.commit`）。不编译。
- `mode=build`：完整编译，跑 `scripts/verify-images.py images ...`，上传 `nx30pro-64m-firmware`（含 `*-sysupgrade.itb`、`*-initramfs-recovery.itb`、manifest、profiles、构建信息与 `sha256sums`）；失败时上传 `nx30pro-64m-build-log`。artifact 保留 30 天，不发布 Release。

命令行等价操作：

```bash
gh workflow run build.yml --repo HeartSprinkles/nx30pro-112m-build --ref revert-64m-layout -f mode=check
gh run list --repo HeartSprinkles/nx30pro-112m-build --branch revert-64m-layout --limit 5
gh workflow run build.yml --repo HeartSprinkles/nx30pro-112m-build --ref revert-64m-layout -f mode=build
```

静态校验（在已执行 `apply` + `configure` 的 OpenWrt 源码目录旁）：

```bash
python3 scripts/verify-images.py config openwrt
python3 scripts/verify-images.py images openwrt/bin/targets/mediatek/filogic artifacts verified-config
```

## 目录结构

```
.
├── .github/workflows/build.yml                 # 手动 check/build；仅 artifact，无发布
├── configs/nx30pro-64m.config                  # 增量配置（PARTSIZE=48 等）
├── device/h3c_magic-nx30-pro-64m.mk            # 设备定义，构建前追加到 filogic.mk
├── dts/mt7981b-h3c-magic-nx30-pro-64m.dts      # 64M + 四分区设备树
├── docs/64m-revert-flash-manual.md             # 现场刷机 / 回退手册（中文）
├── scripts/apply-nx30pro-64m.sh                # 注入 DTS/设备定义，只校验 02_network 的 pdt_data_1 读取
├── scripts/configure.sh                        # 模板 → 裁设备 → 叠加增量 → defconfig → 硬校验
└── scripts/verify-images.py                    # 源码布局 / FIT / manifest / 文件名 / 容量校验
```

`compatible` 保持 `h3c,magic-nx30-pro` 不变，`model` 与上游同为 `H3C Magic NX30 Pro`；`-64m` 只出现在内部设备 profile、DTS 文件名和产物名中，便于与旧 112M 产物区分。`02_network` 的上游读取逻辑不改，也不添加未经实机验证的 MAC 回退。

## 分区布局（上游 974dbf4）

| 偏移 | 大小 | 名称 | 说明 |
| --- | --- | --- | --- |
| `0x0000000` | 1 MiB | BL2 | 引导链；不动 |
| `0x0100000` | 512 KiB | u-boot-env | U-Boot 环境；不动 |
| `0x0180000` | 2 MiB | Factory | 出厂 / 无线校准；只读 |
| `0x0380000` | 2 MiB | FIP | U-Boot 本体；不动 |
| `0x0580000` | 64 MiB | ubi | FIT（内核 + DTB + rootfs）与 `rootfs_data` |
| `0x4580000` | 6 MiB | pdt_data | 只读 |
| `0x4b80000` | 6 MiB | pdt_data_1 | 只读；原 MAC 所在区，当前已被旧 UBI 覆盖 |
| `0x5180000` | 1 MiB | exp | 只读 |
| `0x5280000` | 37.5 MiB | plugin | 只读 |

DTS 的 `ubi` 长度 `0x4000000` 必须与 U-Boot `mtdparts` 中 `ubi` 的 64M 完全一致；`scripts/verify-images.py` 会检查九段偏移连续、总长 128M、只读属性、`IMAGE_SIZE=65536k` 与 `.config` 的 `PARTSIZE=48`。

## 刷机步骤（摘要）

**完整可照做版本、每一步的预期结果和失败回退见 [docs/64m-revert-flash-manual.md](docs/64m-revert-flash-manual.md)。**

1. 备份当前系统配置（只读）与现场 Web UI 整片 flash。
2. 网线接 LAN，按住 reset 上电进入 U-Boot failsafe，打开 `http://192.168.1.1`。
3. 先在 Web UI **Backup** 下载整片 flash；再在 **Environment** 把 `mtd_layout` 与 `mtd_layout_label` 设为 `default`（并把 `mtdparts` 设为下面这行），保存环境。
   ```
   nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),65536k(ubi),6144k(pdt_data),6144k(pdt_data_1),1024k(exp),38400k(plugin)
   ```
4. **按住 reset 重启，再次进入 failsafe**；确认首页 MTD layout 显示 `default`，`ubi` 为 64M，`mtdparts` 已是上行的九分区。若仍显示 112M，停止，不要继续。
5. **Load initramfs** 选 64M 的 `*-initramfs-recovery.itb` 做内存试跑（不写 flash）；能进系统、能看到 64M 分区后再继续。
6. **Flash → Erase** 只擦 `ubi`（先核对偏移 `0x580000`、长度 64M），再 **Firmware update** 上传 64M 的 `*-sysupgrade.itb`。不要动 BL2/u-boot-env/Factory/FIP。
7. 等待自动重启，打开 `http://192.168.1.1`，按手册做开机验收。失败时按手册用 U-Boot failsafe 切回 `immortalwrt-112m` 并写回 112M 回退镜像。

## 已知限制

- 本固件**不能**从当前 112M 系统在线升级（见开头警告）；需要 U-Boot failsafe + 64M 布局。
- `pdt_data_1` 的原 MAC 无法由本次改动恢复。刷回 64M 后分区存在，但内容是残留 UBI 数据、不含原厂 `ethaddr=` 文本，`mtd_get_mac_ascii` 静默返回空（当前 112M 系统下则是 `partition pdt_data_1 not found!`）；`eth0`/`eth1` 仍可能是随机 MAC，需要手工设置稳定 MAC。
- 64M UBI 空间比旧布局少 48M；`PARTSIZE=48` 是初值，构建时若 `check-size` 超出预算会失败，此时应按日志缩小配置/软件包，不能绕过 `verify-images.py`。
- `apply` 只校验 `02_network` 仍恰好包含一次 `wan_mac=$(mtd_get_mac_ascii pdt_data_1 ethaddr)`，不修改它，也不修改 CPU 数。
- 不构建或刷写 BL2 / FIP / U-Boot；U-Boot 改动与 TTL 救砖不在本仓库范围。

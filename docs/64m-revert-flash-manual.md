# H3C Magic NX30 Pro：112M → 上游 64M 分区现场手册

适用：本仓库隔离分支 `revert-64m-layout` 的 64M 构建产物。目标是把当前运行中的 **112M 合并 UBI** 改回上游 **64M UBI + `pdt_data` / `pdt_data_1` / `exp` / `plugin` 四个只读分区**。

> **本手册由用户现场执行。** Bot 在阶段 1 只做源码回退、Actions 构建、只读备份和本手册，**不会刷机、不会改 U-Boot 环境、不会重启设备**。
>
> **先读三遍的核心事实：**
> 1. **64M 镜像绝不能对当前 112M 系统用 `sysupgrade`。** `sysupgrade` 只重写 UBI 里的 `fit` 卷，不改分区表、不重建 UBI；新 FIT 的 DTS 按 64M 挂载，而现有 UBI 是按 112M（896 PEB）建的，重启后 UBI attach 失败 → 软砖。必须走 U-Boot failsafe，先把 U-Boot 布局切到 64M，再擦 UBI、写镜像。
> 2. 改 U-Boot 布局后、完成刷机前，**不要正常重启进旧系统**。旧系统仍带 112M DTS，和新的 64M U-Boot 布局不匹配，会启动失败。每次重启都要按住 reset 进 failsafe。
> 3. 切回 64M 只恢复分区表，**不会恢复被旧 UBI 覆盖的 `pdt_data_1` 原厂 MAC**。恢复后 `pdt_data_1` 是空壳/残留 UBI 数据，MAC 仍取不到。

---

## 0. 当前实测基线（2026-12-22，刷机前）

| 项目 | 实测值 |
| --- | --- |
| 系统 | ImmortalWrt 25.12-SNAPSHOT `r0-974dbf4`，Linux 6.12.118 |
| 运行设备树 model | `H3C Magic NX30 Pro 112M (MTK U-Boot layout)` |
| `/proc/cmdline` | `root=/dev/fit0 rootwait` |
| 分区表来源 | 运行中 FIT 的 flat_dt DTB（不是 U-Boot `mtdparts` 传给内核）；`/proc/cmdline` 无 `mtdparts` |
| U-Boot | `2025.07.1-Mediatek`，`u-boot,bootconf=config-1` |
| U-Boot 环境 | `mtd_layout=immortalwrt-112m`、`mtd_layout_label=immortalwrt-112m`、`mtdids=nmbm0=nmbm0` |
| U-Boot `mtdparts` | `nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)` |
| UBI | 总 896 PEB（126976 B/PEB，108.5 MiB），`fit` 卷 289 PEB（34.9 MiB），`rootfs_data` 581 PEB（70.3 MiB），无空闲 PEB，0 坏块 |
| 唯一上行 | `wwan` → `apcli0` STA 关联 `CMCC-Z3et`，默认路由 `192.168.10.1`；WAN 口 `eth1` down |
| 原 MAC | `pdt_data_1` 分区已不存在；`eth0`/`eth1` 由内核随机生成（`addr_assign_type=1`）；`ethaddr` 环境变量与它们不相同 |

当前 `/proc/mtd`（旧的 112M 状态，供核对）：

```
mtd0 00100000 00020000 "BL2"
mtd1 00080000 00020000 "u-boot-env"
mtd2 00200000 00020000 "Factory"
mtd3 00200000 00020000 "FIP"
mtd4 07000000 00020000 "ubi"
```

---

## 1. 现场准备

### 1.1 物理与网络

- 人必须在设备旁，准备一根网线，把电脑接到 NX30 Pro 的 **LAN 口**（不要接 WAN 口）。
- 进入 failsafe 后原 WiFi / 2.4GHz STA 上行会中断，远程连接会掉；**不要依赖远程操作**。
- 建议关闭电脑上的系统代理 / VPN，否则 `192.168.1.1` 可能打不开。若电脑没有拿到地址，手动设静态 IP：`192.168.1.2/24`，网关 `192.168.1.1`。
- 供电必须稳定，刷写时不要拔电、不要按 reset。建议准备好 TTL 串口线（3.3V）与 [mtk_uartboot](https://github.com/981213/mtk_uartboot) 作为最后救砖手段，但正常流程不需要拆机。

### 1.2 需要下载并核对的文件

从 GitHub Actions 的 `nx30pro-64m-firmware` artifact 下载并解压：

- `*-h3c_magic-nx30-pro-64m-initramfs-recovery.itb`（内存试跑，不写 flash）
- `*-h3c_magic-nx30-pro-64m-squashfs-sysupgrade.itb`（最终写入）
- `sha256sums`（与两镜像放在同一目录）

另需保留 **112M 回退镜像**（旧的 `main` 构建，产物名含 `h3c_magic-nx30-pro-112m`）。已下载到 `/home/shaky/nx30-revert-64m/artifacts/112m/`（来自 run 50663487047，head `2d733459f0386ff4dc385f5a00cc6cf585a23bbd`，artifact `nx30-112m-firmware`，已解压 14 个文件）：
- `immortalwrt-mediatek-filogic-h3c_magic-nx30-pro-112m-squashfs-sysupgrade.itb`：36,663,581 B，SHA256 `47ac1c34f8e6490525260de8a33766a513b3d9bdc2794dfceb37ac917dbbf999`
- `immortalwrt-mediatek-filogic-h3c_magic-nx30-pro-112m-initramfs-recovery.itb`：31,326,208 B，SHA256 `12b7205804d527adc12047c44468fb9f761b5506fa417972b70794df66b38102`

64M 两镜像（`nx30pro-64m-firmware` artifact，构建提交 `b053b928bd588edfd73a38c11c2902f41f6d12b8`）：
- `immortalwrt-mediatek-filogic-h3c_magic-nx30-pro-64m-initramfs-recovery.itb`：33,816,576 B，SHA256 `2ad7335a737b7104a55344d9030b840f4120308823898988fb345e97b971d9e2`
- `immortalwrt-mediatek-filogic-h3c_magic-nx30-pro-64m-squashfs-sysupgrade.itb`：39,960,860 B，SHA256 `878d630dcfdd33f75fc53a14f3a8bbd650027d6cf7a1b9915ecbe09979a2ba4d`

已对该 artifact 解压并运行 `sha256sum -c sha256sums`，10 项全部 OK（无 FAILED）。

下载后核对（应无 FAILED）：

```bash
cd <下载并解压的目录>
sha256sum -c sha256sums
```

**不要**用 64M 的 `sysupgrade.itb` 去点当前系统的 LuCI「升级」或执行 `sysupgrade`。

---

## 2. 进入 U-Boot failsafe Web UI

1. 接好网线，设备断电（拔电源）。
2. **按住 reset 键不放**，接通电源。
3. 保持按住约 5–10 秒，直到指示灯进入 failsafe 状态 / 浏览器能打开 `http://192.168.1.1`（部分固件也可用 `http://failsafe.lan`）。
4. 松开 reset。浏览器强制刷新 `http://192.168.1.1`。

应看到 U-Boot failsafe 的 **FIRMWARE UPDATE** 首页（左侧/顶部导航含 `Firmware update`、`Load initramfs`、`Backup`、`Flash`、`Environment`、`UBI Management`）。确认 U-Boot 版本为 `2025.07.1-Mediatek` 附近的本机版本。

> 如果进不了 failsafe：不要盲刷。先检查网线/静态 IP/浏览器代理，再重试；仍不行则改用 TTL（见第 9 节）。

---

## 3. 第一步永远是备份（Web UI）

1. 打开 **Backup**（备份）。
2. `Mode` 选 **Partition backup**。
3. `Target` 选 **`[MTD] Full disk (nmbm0) (...)`**（若列表没有整片项，则依次备份 `BL2`、`u-boot-env`、`Factory`、`FIP`、`ubi` 全部分区；不能只备份 ubi）。
4. 点击 **Download**，等待完成；浏览器可能先询问保存位置。建议命名为 `nx30pro-112m-uboot-fullflash.bin`，放到独立目录。
5. 检查文件非 0 字节、大小与页面显示一致。**没有这份备份，不要继续。**

另外在 **Firmware update** 首页截图/抄下当前 `MTD layout` 与 `mtdparts`（应为 `immortalwrt-112m` 和 `112M(ubi)`），在 **Environment** 页面截图保存当前变量（尤其 `mtd_layout`、`mtd_layout_label`、`mtdparts`、`mtdids`）。

> **阶段 1 的设备只读 SSH 备份没有做成**：本轮开始时 WSL 所在网络为 `192.168.10.4/24`，已无 `192.168.1.0/24` 路由，`192.168.1.1` 的 22/80 都超时。所以**目前没有任何设备备份文件，本手册第 3 节的现场整片备份是你唯一的一份**，必须先完成并核对后才能继续。它不含更早被覆盖的原厂 MAC 数据。

---

## 4. 把 U-Boot 布局切到 `default`（64M）

依据：U-Boot 仓库 `uboot-mtk-20250711/arch/arm/dts/mt7981-h3c_magic-nx30-pro.dts` 的 `mtd-layout` 节点中，64M 原厂布局的 label 是 **`default`**，112M 的 label 是 `immortalwrt-112m`。`document/mtd_layout_summary.md` 也确认 `default` 对应九分区 64M 布局。

1. 打开 **Environment**（U-Boot 环境变量）页面。
2. 用 **Name / Value + Add / Update** 依次设置（每设一个确认成功）：

   | Name | Value |
   | --- | --- |
   | `mtd_layout` | `default` |
   | `mtd_layout_label` | `default` |
   | `mtdparts` | `nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),65536k(ubi),6144k(pdt_data),6144k(pdt_data_1),1024k(exp),38400k(plugin)` |

   - `mtdids` 保持 `nmbm0=nmbm0`，**不要改**。
   - 不要修改 `ethaddr`、`bootcmd` 或其他变量；不要点 `Reset to defaults` / `Restore`。
   - 64M 布局的 `ubi` 是 `65536k`（64M）；其余四个只读分区必须都保留。`mtdparts` 只是显式写死，重启后 U-Boot 会按 `mtd_layout=default` 自动重建并核对成同一串。
3. 每次 `Add / Update` 都会写回环境；点击 **Refresh** 或查看操作日志确认三个变量值正确。

> **为什么不能只改 Firmware update 页面的 `Choose mtd layout` 下拉？** 该下拉在固件上传流程里才会应用布局，依赖正在运行的 U-Boot 对 MTD 的重新探测；本手册采用更可复核的 `Environment` 修改 + 重启重新探测路径。如果你已经在 Firmware update 页面看到下拉，必须确认它选的是 `default`，**绝不能选 `immortalwrt-112m`**；不确定就回到 Environment 路径。

### 4.1 重启回 failsafe，让新布局生效

**关键：这次重启不能正常引导旧系统。**

1. 用设备断电再上电的方式重启（或在确认能立即按住 reset 时用 Reboot 页）。
2. **上电同时按住 reset**，保持到再次进入 failsafe Web UI。
3. 打开首页 / Environment 核对：
   - `MTD layout` / `mtd_layout` = `default`
   - `ubi` = **64 MiB**（64M）
   - `mtdparts` = 上行九分区字符串，`ubi` 是 `65536k(ubi)`，后面依次有 `6144k(pdt_data),6144k(pdt_data_1),1024k(exp),38400k(plugin)`
   - `mtdids` 仍为 `nmbm0=nmbm0`
4. **任何一项不符就停止**，不要擦除或写 flash；先修正环境并再次重启核对。

此时 `Flash` 页面的 Target 列表应显示 64M 的 `ubi` 以及 `pdt_data` / `pdt_data_1` / `exp` / `plugin` 等新分区。若还显示 112M，说明重启没进到新布局或变量没保存，回到上一步。

---

## 5. 先用 recovery.itb 做 Initramfs 内存试跑（不写 flash）

1. 导航 **Load initramfs**（标题 `LOAD INITRAMFS` / `BOOT FROM MEMORY`）。
2. 选择 64M 的 `*-h3c_magic-nx30-pro-64m-initramfs-recovery.itb`，点击 **Upload**，等待上传并核对文件名、大小、MD5。
3. 若页面出现 `Choose mtd layout` 下拉，确认选 **`default`**（不是 `immortalwrt-112m`）。
4. 点击 **Boot**。设备从内存启动临时 OpenWrt，不写 flash。

进入临时系统后（`http://192.168.1.1`，刚启动可能无密码或需设密码）：

- 确认系统版本/内核启动，查看 `cat /proc/mtd`：应有 `ubi` **`04000000`**（64M）以及 `pdt_data`、`pdt_data_1`、`exp`、`plugin` 等条目（mtd4..mtd8）。
- `cat /sys/firmware/devicetree/base/model` 应为 `H3C Magic NX30 Pro`；`cat /proc/cmdline` 仍为 `root=/dev/fit0 rootwait`。
- 检查无线/有线基本可用即可。**不要在这个 initramfs 里点 sysupgrade 写 flash**（内存系统重启后不保留；写 flash 必须回 U-Boot 入口）。
- 试跑完成后，**断电、按住 reset 重新上电**，回到 U-Boot failsafe Web UI（不要让它正常引导：此时 flash 里还是旧 112M FIT，和新 64M 布局不兼容）。

> 如果 initramfs 都无法启动：停止，不要写 flash，记录屏幕/日志并回报。

---

## 6. 擦除 ubi（只擦 ubi）

1. 回到 U-Boot failsafe，先再次确认首页为 `default`、64M 布局。
2. 打开 **Flash**（`FLASH EDITOR`）。
3. `Target` 选 **`ubi`**（分区内相对地址）。
4. `Start` 填 **`0`**，`End` 填 **`64M`**（也可写 `0x4000000`）；页面的范围提示应显示大小约 64 MiB。
5. 核对 warning：**只擦 `ubi`，不要碰 BL2、u-boot-env、Factory、FIP、pdt_data、pdt_data_1、exp、plugin**。点击 **Erase**，在确认框中确认。
6. 等待完成（NAND 擦除需要一些时间），不要断电。日志应显示擦除成功；不要重复误点其他分区。

> 擦除后 UBI 里原有 FIT 与 rootfs_data 被清空，这是预期结果；下一步写入新固件。

---

## 7. 写入 64M sysupgrade.itb

1. 打开 **Firmware update**（首页 `FIRMWARE UPDATE`）。
2. 确认页面显示 `MTD layout` 为 `default`，`ubi` 为 64M。若出现 `Choose mtd layout` 下拉，选 **`default`**。
3. 选择 64M 的 `*-h3c_magic-nx30-pro-64m-squashfs-sysupgrade.itb`，点击 **Upload**。
4. 上传完成后页面显示 File / Size / MD5 / MTD layout。**再次核对**：文件名含 `h3c_magic-nx30-pro-64m` 与 `squashfs-sysupgrade.itb`，大小与本地一致，布局为 `default`。
5. 点击 **Update** 开始写入。等待进度到 100% 与成功提示；期间不要断电、不要刷新页面、不要操作设备。
6. 写入完成后设备会自动重启（若页面提示可手动重启，则等待/重启）。首次启动会创建 UBI 卷、格式化 overlay，可能需要 1–3 分钟。

> 若 Update 报错、校验失败或卡住：不要反复重试写入。先记录错误信息；可按第 9 节回到 failsafe 重来。若设备无法启动但还能进 failsafe，优先重新擦 ubi 后用正确文件重刷。

---

## 8. 开机验收

浏览器打开 `http://192.168.1.1`（首次可能要求设 root 密码）。SSH（若已开）后逐项核对：

```bash
cat /proc/cmdline                    # 应为 root=/dev/fit0 rootwait
cat /sys/firmware/devicetree/base/model   # 应为 H3C Magic NX30 Pro
cat /proc/mtd                        # 应见 ubi 04000000，及 pdt_data/pdt_data_1/exp/plugin
ubinfo -a                            # ubi0: total 512 PEB, 0 bad, 0 available；fit/rootfs_data 卷
df -h                               # /overlay 应已挂载可用（约 20M 上下，以实际为准）
ip -br link                          # 确认有线/无线接口
ubus call system board              # 确认 release/board 正常
```

预期关键结果：

- `mtd4 ubi` 大小为 `04000000`（64M）；后面依次能看到 `pdt_data`（`00600000`）、`pdt_data_1`（`00600000`）、`exp`（`00100000`）、`plugin`（`02580000`）。
- `model` 为 `H3C Magic NX30 Pro`，不再是 `...112M...`。
- `ubinfo -a` 的 `total eraseblocks` 为 **512** 左右（以 UBI 实际保留块为准），不是旧的 896。
- U-Boot 环境仍是 `mtd_layout=default` / `mtd_layout_label=default`；重新进 failsafe 首页应显示 `default` 和 64M。
- 旧系统配置如通过 `sysupgrade -b` 备份过，可在新系统 LuCI 的备份/恢复里按需恢复；恢复后重点检查 `network` / `wireless`，因为旧配置里有空 MAC 占位项。

### 8.1 已知且预期存在的 MAC 问题（不是本次刷机新产生）

- 原 `pdt_data_1` 内容在之前的 112M 转换时已被 UBI 覆盖，切回布局只恢复分区壳，**不会恢复原厂 MAC**。
- 上游 `02_network` 仍执行 `wan_mac=$(mtd_get_mac_ascii pdt_data_1 ethaddr)`。刷回 64M 后，`pdt_data_1` 存在，但内容是残留 UBI 数据、不含原厂 `ethaddr=` 文本，`get_mac_ascii` 通常**静默返回空**（在当前 112M 系统下则是 `partition pdt_data_1 not found!`）。所以 `eth0` / `eth1` 仍可能由内核随机生成，MAC 每次重启变化。
- 如果需要稳定 MAC：在新系统 LuCI / UCI 中给 `eth0`、`eth1`（以及需要时 `br-lan`）设置你选定的 MAC 并保存。不要声称找回了原厂 MAC；只有你手上另有一份**112M 改造之前**的原厂整片备份时才可能另行恢复，当前这份 112M 备份不含它。

---

## 9. 失败与回退（回到 112M）

### 9.1 还能进 U-Boot failsafe（最常见）

1. 断电，按住 reset 上电，重新进入 `http://192.168.1.1` failsafe。
2. 打开 **Environment**，改回：

   | Name | Value |
   | --- | --- |
   | `mtd_layout` | `immortalwrt-112m` |
   | `mtd_layout_label` | `immortalwrt-112m` |
   | `mtdparts` | `nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)` |

   点击 Add / Update 保存。
3. 断电并按住 reset 重新上电进 failsafe，确认首页显示 `immortalwrt-112m`、`ubi` 为 112M。
4. **Flash** → Target `ubi`，Start `0`，End `112M`（或 `0x7000000`），Erase。只擦 ubi，不要碰 mtd0–mtd3。
5. **Firmware update**：若出现布局下拉，选 `immortalwrt-112m`；上传并 Update 112M 回退镜像（`*-h3c_magic-nx30-pro-112m-...sysupgrade.itb`），核对文件名/大小/布局后再写入。
6. 等待重启，确认回到 112M 可启动状态。

> 回退恢复的是旧 112M 布局与可启动性；新 64M 写入过程中擦掉的旧 rootfs/overlay 不会回来。112M 回退 sysupgrade 镜像：36,663,581 B，SHA256 `47ac1c34f8e6490525260de8a33766a513b3d9bdc2794dfceb37ac917dbbf999`；initramfs-recovery 镜像：31,326,208 B，SHA256 `12b7205804d527adc12047c44468fb9f761b5506fa417972b70794df66b38102`。

### 9.2 进不了 Web UI / 无法启动

- 先重试“断电 + 按住 reset 上电”，确保按住足够久；检查网线与静态 IP。
- 如果 U-Boot 仍能运行但 Web UI 不可用：用 TTL 串口（3.3V，115200 8N1）接 UART，在 U-Boot 命令行里检查/修正 `mtd_layout` 环境，或使用 [mtk_uartboot](https://github.com/981213/mtk_uartboot) 通过串口把 RAM 版 BL2 推入内存，再进 Web UI 刷回 112M。TTL 需要拆机与串口工具，有操作风险，务必先确认线序与电平。
- 若连 U-Boot 都损坏，才需要考虑外部编程器/整片离线刷写等更高级手段；这会直接覆盖 flash，丢数据风险最高。**在没有完整备份和确认设备型号/闪存参数前不要做。**

### 9.3 风险汇总

| 风险 | 说明 |
| --- | --- |
| 误用 sysupgrade | **最高**：64M 镜像写进当前 112M 系统必然 UBI attach 失败；本手册全程走 U-Boot failsafe。 |
| 断电 / 误擦 | 擦写 ubi 时断电可能损坏 UBI，导致不能启动；BL2/FIP/Factory 若误擦会变砖或丢校准，需 TTL/编程器救砖。 |
| 断网 | 进入 failsafe 会断当前唯一 2.4GHz STA 上行；现场用网线直连，远程无法救。 |
| MAC | 原厂 MAC 已不可从当前 flash 恢复；恢复布局后仍需手工设置稳定 MAC。 |
| 回退 | 可通过 failsafe 切回 `immortalwrt-112m` 并刷回 112M 镜像；回退不恢复旧数据。 |

---

## 10. 现场检查清单（打印/勾选）

- [ ] 已下载 64M recovery、64M sysupgrade、112M 回退镜像，并核对 SHA256。
- [ ] 网线接 LAN，电脑可打开 `http://192.168.1.1`，已进 U-Boot failsafe。
- [ ] 已用 Backup 下载整片 flash（或全部分区）备份并验证大小非零。
- [ ] 已保存当前 Environment 截图。
- [ ] `mtd_layout=default`、`mtd_layout_label=default`、`mtdparts` 为九分区 64M 字符串、`mtdids=nmbm0=nmbm0`。
- [ ] 重启回 failsafe 后首页显示 `default` 与 64M ubi（不是 112M）。
- [ ] 已用 64M initramfs 内存试跑成功，并回到 failsafe。
- [ ] Flash Editor 只擦除 `ubi`（Start 0 / End 64M），未动其他分区。
- [ ] Firmware update 页面布局为 `default`，上传的是 `*-h3c_magic-nx30-pro-64m-squashfs-sysupgrade.itb`，MD5/大小正确，已点击 Update 并等待成功。
- [ ] 开机后 `/proc/mtd` 有 64M `ubi` + 四个只读分区，model 为 `H3C Magic NX30 Pro`，`ubinfo -a` 正常。
- [ ] 已知悉原 MAC 不会恢复，已决定是否手工设置稳定 MAC。
- [ ] 若失败，按第 9 节已能回到 failsafe 切 `immortalwrt-112m` 并刷 112M 镜像。

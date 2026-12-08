# H3C Magic NX30 Pro · 112M 大分区 ImmortalWrt 固件（GitHub Actions 自动编译）

用 GitHub Actions 云端编译 **H3C 新华三 NX30 Pro** 的 ImmortalWrt 固件：

| 项目 | 内容 |
| --- | --- |
| 源码 | [chasey-dev/immortalwrt-mt798x-rebase](https://github.com/chasey-dev/immortalwrt-mt798x-rebase) 分支 `25.12`（内核 6.12） |
| 配置 | 源码自带的 **`defconfig/mt7981-ax3000.config`** 为基准，只把设备列表裁到我们这一个 |
| 分区 | **112M 大分区**布局（`ubi` 从 64M 扩到 112M，吃掉 `pdt_data`/`pdt_data_1`/`exp`/`plugin`） |
| WiFi | MTK 闭源 **`mt_wifi`**（mtk-openwrt-feeds），不是开源 mt76 |
| 主题 | `luci-theme-argon`（源码模板自带，已默认启用） |
| 代理 | [kenzok8/openwrt-honk](https://github.com/kenzok8/openwrt-honk)（Honk eBPF 透明代理及 LuCI 管理界面） |
| 刷写 | 通过 [Yuzhii0718/bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) 的 U-Boot Web UI 刷入 |

---

## 一、构建与交付

1. 在 Actions 选择 **NX30 Pro 112 MiB CI**，先运行默认 `check`。它解析固定版源码和 feeds、生成 `.config` 并核对必需包，不编译固件。
2. 配置通过后，手动选 `build`。同一入口会再做配置校验，然后完整编译。只有两份镜像的 FIT 内容、112 MiB 分区边界、容量和软件包清单均通过，才上传 `nx30-112m-firmware`（保留 14 天）。
3. 下载后执行 `sha256sum -c sha256sums`，确认实机布局与目标一致，并用新产物跑 `sysupgrade -T`。已有实机验证不能替代新版验证。
4. CI 不创建或修改 tag、Release，也不刷机。确认版本和实机验证结果后，由维护者另行审批发布。

`build` 只缓存有大小上限的编译缓存，不存整棵构建目录。相同分支、相同模式的新请求取消旧任务；推代码和打 tag 不会触发完整构建。

## 二、维护入口

- `configs/sources.lock`：锁定 ImmortalWrt 派生源码、官方 feeds 和 Honk 的 Git SHA；升级时更新锁文件并重新跑 `check`。
- `scripts/prepare.sh`：配置检查、完整构建共用的取源码与注入入口。Honk 从专用 feed 安装，地理数据走官方 packages feed，不混装整个第三方软件源。
- `configs/required-packages.txt`：配置与最终包清单共用的门禁。无线管理页不可缺失。
- `scripts/verify-images.py`：核验升级与恢复镜像的实际 FIT 载荷、设备树和容量。升级包按可用 UBI 擦除块计预算，为可写数据保留至少 64 个 LEB（按本机观察到的 UBI 开销计算）。不替代签名验证、无线和 Honk 运行测试。

## 三、分区布局（关键）

```
偏移        大小      名称
0x0000000   1M        BL2            (U-Boot 引导链，不动)
0x0100000   0.5M      u-boot-env     (U-Boot 环境变量)
0x0180000   2M        Factory        (无线校准数据，不动)
0x0380000   2M        FIP            (U-Boot 本体)
0x0580000   112M      ubi            ← 原厂 64M，这里扩到 112M
```

原厂的 `pdt_data` / `pdt_data_1` / `exp` / `plugin` 四个分区被合并进 `ubi`，这就是多出来的 48M 空间（主要给 overlay / Docker / Honk 路由数据等）。

⚠️ **两个副作用，必须知道：**

1. **原机 MAC 来源会丢**。原厂固件把以太网 MAC 以文本形式存在 `pdt_data_1` 分区里，大分区布局不再有这个分区。
   上游 `board.d/02_network` 仍从 `pdt_data_1` 读取 MAC。当前构建脚本不会假设 `Factory` 或 U-Boot 环境里存在可读的 `ethaddr`，因为这两个位置尚未在本机验证。刷机前必须记录原 MAC，刷后核对接口 MAC；如不正确，按记录手动恢复：
   ```sh
   # 在原厂/旧固件上执行
   mtd_get_mac_ascii pdt_data_1 ethaddr
   ```
2. **原厂插件与出厂信息不可恢复**（除非你有整片 flash 备份）。刷机第一步永远是备份。

> DTS 里的 `compatible` 故意保持 `h3c,magic-nx30-pro` 不变，只改 `model`。
> 因为 `board.d/02_network` 是按 `board_name` 匹配来分配 LAN/WAN 口的，改了会导致没网。

---

## 四、刷机步骤

### 4.0 前置条件

固件走的是 **OpenWrt U-Boot 布局**（`KERNEL_IN_UBI=1`，内核+rootfs 打包成 FIT 放进 UBI 卷 `fit`，
内核用 `root=/dev/fit0` 挂根），所以 U-Boot 必须能**从 UBI 的 `fit` 卷启动 FIT**。

实测这台机器的情况（`/sysinfo`、`/env/list` 读出来的）：

```
U-Boot 2025.07.1-Mediatek  384fdd8  build_variant=default   ← NMBM 开启
mtdids   = nmbm0=nmbm0
mtdparts = nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)
nmbm0 bad     → 空（0 坏块）
nmbm0 mapping → 空（逻辑块 == 物理块）
```

结论：**`default` 变体也能用，不需要换成 `ubootmod`**。原因有两条：

1. 这个 u-boot 虽然叫 default，但已经支持从 UBI 卷 `fit` 启动 FIT（刷入时日志里是
   `Updating volume 'fit' ... OK`），并且内置了 `immortalwrt-112m` 布局；
2. 我们的内核**没有 NMBM 驱动**，但该闪存 0 坏块、NMBM 映射恒等，所以内核按裸 NAND 读到的
   数据与 u-boot 通过 `nmbm0` 写入的完全一致——已实机验证可正常启动。

> 唯一需要留意的长期风险：如果这块闪存将来出现坏块，u-boot 的 NMBM 会把坏块重映射到别处，
> 而内核按裸地址读就会错位。真遇到这种情况，再换 `ubootmod` 变体（关 NMBM）即可，
> 那一步要动 BL2、有变砖风险，需备好 TTL + [mtk_uartboot](https://github.com/981213/mtk_uartboot)。

### 4.1 备份（务必）

网线接 LAN 口，按住 reset 上电进入 failsafe Web UI（`http://192.168.1.1` 或 `http://failsafe.lan`），
用 **Backup** 功能下载整片 flash 备份，另存好。

### 4.2 确认 ubi 分区是 112M

在 Web UI 首页确认 `MTD layout` 显示为 `immortalwrt-112m`，`ubi` 分区为 **112M / 114688k**。
本机出厂即是这个值，一般无需改动：

```
mtdparts=nmbm0:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)
```

如果显示的是原厂 64M 布局，在 **环境变量 / Environment** 页面改成上面这行（`nmbm0` 前缀要与
`mtdids` 一致，不要写成 `spi-nand0`），保存并重启后再确认。

> 必须写死 `112M`（或 `114688k`），不要用 `-(ubi)`。`-` 表示“到 flash 末尾”（约 122.5M），
> 与内核 DTS 里的 112M 不一致，会导致 UBI 挂载失败。

### 4.3 刷入固件

1. Web UI → **Flash editor** → 选中 `ubi` → **Erase**（NAND 设备必须擦除，否则旧的 UBI 元数据会干扰）。
2. Web UI → **固件升级 / Firmware upgrade** → 上传 `*-sysupgrade.itb`。
3. 等待写入完成，设备自动重启（首次启动要格式化 overlay，约 1~2 分钟）。
4. 浏览器打开 `http://192.168.1.1`，无密码直接登录。

### 4.4 救砖 / 验证

- `*-recovery.itb` 是 initramfs 镜像，可以在 Web UI 的 **Initramfs** 里直接内存启动，用来验证固件是否正常，不写 flash。
- 真砖了：TTL 接串口 → `mtk_uartboot` 推一个 RAM 版 BL2 → 进 Web UI 重刷 BL2/FIP。

---

## 五、开机后

- **主题**：`luci-theme-argon`（模板自带）。
- **Honk**：菜单「服务 → Honk」，先完成初始化与系统检查，再配置节点和路由并启动。Honk 基于 eBPF；要求内核 6.12+、BTF 与相应 eBPF 配置。
- **overlay 空间**：`df -h /overlay` 显示实际余量；112 MiB 是 UBI 分区总量，不是可写空间。

---

## 六、自定义

| 想改什么 | 改哪里 |
| --- | --- |
| 加软件包 | `configs/nx30pro-112m.config` 里加 `CONFIG_PACKAGE_xxx=y` |
| 改分区大小 | 同时改三处：DTS 的 `reg`、`device/*.mk` 的 `IMAGE_SIZE`、刷机时的 `mtdparts` |
| 换/加主题 | 在 config 里加 `CONFIG_PACKAGE_luci-theme-xxx=y`（模板已带 argon，不再是 Glass） |
| 换源码分支 | `configs/sources.lock` 中的源码 SHA（同时审阅 feeds）（注意其它分支不一定是 6.12 内核，DTS 目录结构可能不同） |

---

## 七、已知限制

- **只编译一个设备**（模板 92 个里裁到 1），没有开 `CONFIG_ALL`；想加包请写进 `configs/nx30pro-112m.config`。
- 大分区布局**不能**用官方 OpenWrt 的 `sysupgrade` 从原厂固件直升，只能走 U-Boot Web UI。
- 如果你把 `IMAGE_SIZE` 改小于实际 rootfs，编译最后一步会报 `Image too big`，不要盲目增大分区上限；先减少镜像内容。
- 本仓库不包含 U-Boot 的编译（用上游 bl-mt798x-dhcpd 的 Actions 即可），也不对你的设备安全负责——刷机前请备份。

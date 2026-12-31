# H3C Magic NX30 Pro · 112M 大分区 ImmortalWrt 固件（GitHub Actions 自动编译）

用 GitHub Actions 云端编译 **H3C 新华三 NX30 Pro** 的 ImmortalWrt 固件：

| 项目 | 内容 |
| --- | --- |
| 源码 | [chasey-dev/immortalwrt-mt798x-rebase](https://github.com/chasey-dev/immortalwrt-mt798x-rebase) 分支 `25.12`（内核 6.12） |
| 配置 | 源码自带的 **`defconfig/mt7981-ax3000.config`** 为基准，只把设备列表裁到我们这一个 |
| 分区 | **112M 大分区**布局（`ubi` 从 64M 扩到 112M，吃掉 `pdt_data`/`pdt_data_1`/`exp`/`plugin`） |
| WiFi | MTK 闭源 **`mt_wifi`**（mtk-openwrt-feeds），不是开源 mt76 |
| 主题 | `luci-theme-argon`（源码模板自带，已默认启用） |
| 代理 | [nikkinikki-org/OpenWrt-nikki](https://github.com/nikkinikki-org/OpenWrt-nikki)（mihomo 透明代理，含 `mihomo-meta` 内核） |
| 刷写 | 通过 [Yuzhii0718/bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) 的 U-Boot Web UI 刷入 |

---

## 一、快速开始

1. 在 GitHub 新建一个仓库（Public 或 Private 都可以）。
2. 把本目录下**所有文件**（包括隐藏目录 `.github/`）推上去：

   ```bash
   cd nx30pro-112m-build
   git init
   git add -A
   git commit -m "init: NX30 Pro 112M build"
   git branch -M main
   git remote add origin https://github.com/<你的用户名>/<仓库名>.git
   git push -u origin main
   ```

3. 打开仓库 → **Actions** 标签 → 左侧 `Build ImmortalWrt (NX30 Pro 112M)` → **Run workflow**。
4. 约 1.5~3 小时后（实测 1 小时 32 分；`mihomo-meta` 要从源码编译），在本次运行页面的 **Artifacts** 下载 `immortalwrt-h3c_magic-nx30-pro-112m`。
   也可以打 tag 触发：`git tag v1.0 && git push origin v1.0`。

> **`main` 或 tag 构建成功会自动发布 Release**：修复分支仅上传 Artifact。`main` 手动触发时 tag 为
> `v25.12-112m-YYYYMMDD-HHMM`，打 tag 触发时直接用你的 tag。正文会带上源码、分区、
> WiFi 方案和刷机要点，产物含 `sysupgrade.itb` / `recovery.itb` / `sha256sums` / `.manifest` 等。

> 失败时下载 `build-log` 工件，里面是完整的编译输出。

---

## 二、目录结构

```
.
├── .github/workflows/build.yml          # 编译流水线
├── .github/workflows/config-check.yml   # 只生成 .config 做校验，不编译（约 2 分钟）
├── configs/nx30pro-112m.config          # 增量配置（只写模板里没有的项）
├── device/h3c_magic-nx30-pro-112m.mk    # 设备定义，追加到 filogic.mk
├── dts/mt7981b-h3c-magic-nx30-pro-112m.dts   # 112M 分区设备树
├── scripts/apply-nx30pro-112m.sh        # 注入 DTS/设备定义，含 MAC 降级补丁
├── scripts/nx30pro-mac.sh               # 按读取结果与格式校验 MAC 来源
├── scripts/verify-images.py             # 必需产物 / 软件包 / 容量硬校验
└── scripts/configure.sh                 # 模板 → 裁设备 → 叠加增量 → defconfig → 硬校验
```

流水线只做四件"必须做的事"，其余一概不动：

1. **取模板**：`cp defconfig/mt7981-ax3000.config .config`
2. **裁设备**：删掉模板里全部 92 个设备，只留 `h3c_magic-nx30-pro-112m`
3. **注入 112M**：新 DTS、设备定义、`02_network` 的 MAC 降级
4. **加一个 feed**：nikki

软件包 / 工具链 / `CONFIG_DEVEL` / 闭源 WiFi 开关全部沿用模板，不覆盖。

> 想先验证配置、不花 2 小时编译，就跑 `Config Check (no build)` 工作流，
> 2 分钟生成 `.config` 并做硬校验（设备唯一性、nikki、mt_wifi 等）。

---

## 三、分区布局（关键）

```
偏移        大小      名称
0x0000000   1M        BL2            (U-Boot 引导链，不动)
0x0100000   0.5M      u-boot-env     (U-Boot 环境变量)
0x0180000   2M        Factory        (无线校准数据，不动)
0x0380000   2M        FIP            (U-Boot 本体)
0x0580000   112M      ubi            ← 原厂 64M，这里扩到 112M
```

原厂的 `pdt_data` / `pdt_data_1` / `exp` / `plugin` 四个分区被合并进 `ubi`，这就是多出来的 48M 空间（主要给 overlay / Docker / nikki 规则等）。

⚠️ **两个副作用，必须知道：**

1. **原机 MAC 会丢**。原厂固件把以太网 MAC 以文本形式存在 `pdt_data_1` 分区里，大分区布局不再有这个分区。
   构建脚本给 `board.d/02_network` 安装校验函数，依次尝试 `pdt_data_1`、`Factory` 和
   U-Boot 环境中的 `ethaddr`，仅接受格式正确的非零单播 MAC。分区不存在时即使函数
   返回成功，也会继续尝试下一个来源；全部失败时记录系统日志，不用空值计算 LAN MAC。
   **后两个位置未保证保存原机 MAC，`fw_printenv` 也可能不可用，因此必须在刷机前记下原 MAC。**
   刷完后在 LuCI「网络 → 接口 → 设备」里核对，必要时按记录手动恢复：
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

**内核直接访问 NAND，没有 NMBM 映射驱动。U-Boot 必须采用一致的 NAND 访问方式。**
如果启动日志或环境显示通过 `nmbm0` 读写，就不能把此固件当作已验证兼容的刷写目标。
即使当前报告 0 坏块、映射恒等，后续 NMBM 重映射仍可能使 U-Boot 和内核看到不同数据。

不要仅凭 `default` / `ubootmod` 变体名称判定兼容。刷写前应从对应引导链的说明、启动日志
和实际 MTD 映射确认：NAND 访问方式一致、支持 UBI `fit` 卷启动、`ubi` 起点与大小一致。
历史上的单机启动记录不构成对其他设备或长期运行的保证。

构建检查无法检测设备上的 BL2/FIP/U-Boot，也不会自动更换引导链。前置条件不能确认时
不要擦除或刷写。更换引导链应按该设备的专用文档执行，并准备整片备份与串口恢复手段。

### 4.1 备份（务必）

网线接 LAN 口，按住 reset 上电进入 failsafe Web UI（`http://192.168.1.1` 或 `http://failsafe.lan`），
用 **Backup** 功能下载整片 flash 备份，另存好。

### 4.2 确认 ubi 分区是 112M

在 Web UI 首页确认 `MTD layout` 显示为 `immortalwrt-112m`，`ubi` 分区为 **112M / 114688k**。
`ubi` 起点应为 `0x580000`。分区描述示意如下，`<NAND标识>` 必须取自已确认兼容的实际引导链：

```
mtdparts=<NAND标识>:1024k(bl2),512k(u-boot-env),2048k(Factory),2048k(fip),112M(ubi)
```

如果显示原厂 64M 布局，先确认第 4.0 节的引导链条件，再按其文档修改分区配置。
NAND 标识必须与实际 `mtdids` 一致；不要直接复制占位符，也不要为套用示例改写 `mtdids`。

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
- **nikki**：菜单「服务 → Nikki」，导入订阅后开启即可；内核是 `mihomo`（本固件里由 `mihomo-meta` 提供）。
- **overlay 空间**：112 MiB 是整个 UBI 分区，包含 FIT、UBI 开销、坏块预留和 overlay。
  实际可用空间应以 `df -h` 为准，不会固定有 110 MiB。

---

## 六、自定义

| 想改什么 | 改哪里 |
| --- | --- |
| 加软件包 | `configs/nx30pro-112m.config` 里加 `CONFIG_PACKAGE_xxx=y` |
| 改分区大小 | 同步修改 DTS 的 `reg`、`device/*.mk` 的 `IMAGE_SIZE`、`scripts/verify-images.py` 的容量预算和刷机时的 `mtdparts` |
| 换/加主题 | 在 config 里加 `CONFIG_PACKAGE_luci-theme-xxx=y`（模板已带 argon，不再是 Glass） |
| 换源码分支 | workflow 里的 `REPO_BRANCH`（注意其它分支不一定是 6.12 内核，DTS 目录结构可能不同） |

---

## 七、已知限制

- **只编译一个设备**（模板 92 个里裁到 1），没有开 `CONFIG_ALL`；想加包请写进 `configs/nx30pro-112m.config`。
- 大分区布局**不能**用官方 OpenWrt 的 `sysupgrade` 从原厂固件直升，只能走 U-Boot Web UI。
- FIT 生成流程显式调用 `check-size`。发布前还要求唯一的 sysupgrade、recovery 和 manifest 均存在，
  并校验必需软件包、FIT 文件头和容量；缺失或超限直接失败。112 MiB 分区按 128 KiB PEB、
  124 KiB LEB 计算，预留 26 个 PEB 给 UBI / 环境卷 / 坏块，再预留 64 个 LEB 给 overlay；
  sysupgrade 上限为 102342656 字节（97.60 MiB）。不要仅增大 `IMAGE_SIZE` 绕过实际闪存限制。
- 工具链 / host 缓存只按实际源码提交、全部 Git feed 提交、最终 `.config`、runner 镜像版本及
  本地构建脚本精确复用，不跨不同输入回退。下载缓存独立复用；实际构建输入随 Artifact 保存。
- 本仓库不包含 U-Boot 的编译（用上游 bl-mt798x-dhcpd 的 Actions 即可），也不对你的设备安全负责——刷机前请备份。

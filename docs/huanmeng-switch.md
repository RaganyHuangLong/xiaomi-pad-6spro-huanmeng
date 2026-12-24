# 把 macOS 换成幻梦分支（UniXNU `huanmeng/20261223`）并在本机构建：2026-12-23 安装记录

前一天平板上跑的是上游 `macos-lab` 底座的版本（那一部分的安装记录不在本仓库）。用了一天，觉得不够跟手，12-23 这天把 macOS 的内核、驱动和后台服务整套换成了幻梦分支，并且因为云端构建用不了，改在本机从源码编。本文按顺序记下：为什么换、幻梦和上游差在哪、16GB 机型要改哪些地方、七次开编各死在哪、怎么上机、上机之后出了什么问题。

本文只放方法和结论。不含任何系统镜像、苹果 IPSW、小米线刷包，也不含上游代码。

## 0. 结果

| 项 | 现在的样子 |
|---|---|
| 机器 | 小米平板 6S Pro（sheng，SM8550），16GB + 1TB，安卓 OS3.0.306.0.WNXCNXM，引导程序已解锁 |
| 安卓 | 没动。正常开机进安卓 |
| macOS | 27.3（26C5035r），原生 16 KB 页；幻梦分支 `huanmeng/20261223`，本机 Xcode 26.3 编 |
| 镜像 | `recovery-v1r-16gb-hm23d.avb.img`，104,857,600 字节，sha256 `b4978d6b9a251333c54e64e6a57aa485799a6e9b6d2ba8352847b0898083a1ed`，12-23 22:54 刷进 `recovery_b` |
| 进 macOS | 关机后按住 **电源 + 音量上**。**不要用 `fastboot reboot recovery`**，用了之后每次开机都会进 macOS、进不了安卓，见 9.7 |
| 分区 | 不变：`userdata` 128 GiB 给安卓，`macos` 分区 843.40 GiB |

源码版本（构建清单里的提交号）：UniXNU `cc2d2cff`、UniXNU-sheng `d076e96b`、NativeMetal `40ca63f`、UniXNU-sm8550-common `1c97c288`。完整清单在 [tools/hm/repos-sync.20261223.local.json](../tools/hm/repos-sync.20261223.local.json)。

上机核对过正常的：桌面、Wi-Fi、声音、触控、显示（1524×1016 点，2 倍缩放，固定 120 帧）、硬件视频解码（Chrome 播放视频走 VideoToolbox）。

还没解决或要知道的：

- **Chromium/Electron 应用花屏**。原因和绕过见 [chromium-flicker.md](chromium-flicker.md)（12-24 定位，显卡驱动 NativeMetal 的 FastSync）。
- **没有真睡眠**。合盖、短按电源只熄屏。
- **合盖后屏幕每秒闪一下**，没解决。
- **在 macOS 里点"关机"会直接进 fastboot**，和换之前一样。要真关机就长按电源约 10 秒。
- **装着键盘盖时插充电器**能不能认出，最终版上没有直接验证（见第 9 节）。
- **别用 `fastboot reboot recovery` 进 macOS**。用了之后每次开机都进 macOS、进不了安卓，见 9.7。

## 1. 为什么换

换之前的三天里，"卡"查出来是几件事叠在一起：

1. **用电池时 macOS 的低功耗模式默认是开的**，内核跟着进低功耗，中核和大核限在 1536 / 1843 MHz（满速 2707 / 2956 MHz）。同一段单线程程序慢 2–3 倍。处理：`sudo pmset -b lowpowermode 0`，或者在"系统设置 → 电池"里把低电量模式设成"永不"。代价是更耗电、更热。
2. **Safari 里某些网页在后台一直做动画**，再加几个重页面同开，一个核就被吃满。处理：不用的标签关掉。
3. **点"系统设置"里的选项要慢半拍**。上游 [#276](https://github.com/UniXNU/UniXNU-sheng/issues/276) 报的就是这个，至今没修。幻梦的交接文档里记过同一个现象：当时量到系统设置切换一次要 568–1734 毫秒，原因有三处——显卡调频只监听触屏，不理会键盘盖的触控板和按键；桌面一停顿就掉到低档并休眠；操作期间小核不提速。幻梦分支里这三处都已经改了，上游主线里的默认值不一样。下表是 12-18 版两边显卡调频的默认值：

| 显卡调频的默认值 | 幻梦分支 | 上游主线 |
|---|---|---|
| 最低档 `gpu-dcvs-min` | 3 | 1 |
| 活动时最低档 `gpu-dcvs-active-min` | 3 | 1 |
| 多久没动静算空闲 `gpu-dcvs-idle-ms` | 400 | 80 |
| 触摸后保持高档多久 `gpu-dcvs-boost-ms` | 1000 | 0（等于关） |
| 键盘盖触控板和按键算不算操作 `gpu-dcvs-hid-boost` | 1 | 0 |

4. 试过但没用的：把"显示控制器直接扫描压缩画面"关掉（`sudo sysctl -w hw.unixnu_dpu_ubwc_scanout=0`）反而更差，滚动只有 37–72 帧/秒，开着的时候能到 120。两次操作的内容不同，不算严格对照，但关掉没看到任何好处。**别关它。**

换底座之前还做过三个备用版本，都没上机：纯上游主线的 `k`；只往负载里加两个提速参数的 `m`（`gpu-dcvs-boost-ms=1000`、`gpu-dcvs-hid-boost=1`）；云端编的 `mc`（上游底座 + 充电修复 + 那两个参数）。

最后定下来的是：底座换成幻梦的最新版，查充电问题，构建改在本机做。

## 2. 幻梦分支是什么

- 作者 zus12873。代码在各仓库的 fork 里，分支名 `huanmeng/main`（停在 12-18）和 `huanmeng/20261223`（12-23 推的，最新）。
- [zus12873/unixnu-huanmeng](https://github.com/zus12873/unixnu-huanmeng) 是编排层：README 里的快速开始、`check-env.sh`、`manifest/repos-sync.json`（锁 22 个仓库的提交号）。它自带的清单停在 12-18，要用最新版得自己按 `huanmeng/20261223` 分支头和主仓记的子模块锁定生成一份。
- **没有现成镜像**：作者名下没有发布过任何镜像，要自己编。
- 和上游主线是两条分得很开的线，不是上游加几个补丁。和"跟手"有关的差别是第 1 节那张表，另有上游没有的显示代码（第二扫描层 `kern.unixnu_dpu_layers`）。其他差别：音频走用户态的 HAL、焦点笔、`timebase-hz=24000000`、`vm_compression_limit=163840`。
- **作者是 12GB 机型**，板级默认值按 12GB 定：数据区 210 GiB、文件句柄上限 32768。12-18 版的负载卷大小、内存窗口和固件也是 12GB 专用，12-23 版的负载卷和内存窗口已经改成通用值。16GB 机型还要改哪些，见第 5 节。
- 作者自己的"不通/受限"清单里有"Electron/Chromium 应用花屏、偶发冻死，未定位"。他那台也一样。

## 3. 总体做法

一句话：**只编幻梦的内核和负载，固件沿用原来能启动的那份，分区和开机方式都不变。**

```
取幻梦源码（41 个仓库按清单到位）
  → 适配这台平板（hm_adapt.py，12 处）
  → 组装构建树，把编到一半才会联网下载的输入提前取好
  → 断网编内核和负载（漏了输入当场报错）
  → 核对负载（hm_verify.py）
  → 负载装进原厂 vendor_boot 的内存盘槽，和原固件凑成一对（hm_assemble.py）
  → 做成 recovery 镜像（make_recovery_v1 → make_variant → wrap_avb）
  → 临时启动验证 → 刷 recovery_b
```

为什么固件可以不动：

- 幻梦的内核和负载，经"固件 → DarwinBoot → 内核"这层的约定，和原来那套是一样的：`BootShim.S` 逐字节相同，内存盘都走设备树的 `/chosen` 传进去，负载格式 `UNXNFAT1` 的打包脚本也相同。所以原来那份固件读得到幻梦编出来的负载。
- 原来那份固件（上游 uefi-sheng `5ab39e04`，构建时 `SHENG_RAM_GB=16`）已经带着 16GB 的内存映射。幻梦 12-18 版的固件是 12GB 专用，换它反而要多改一处。12-23 版的固件我没核实，也没用。
- 固件那份文件：`boot-v4-16gb.img`，1,064,960 字节，sha256 以 `7d19efd7` 开头，是前一天的云端构建产物里拆出来的，逐字节原样使用。

**前提**：平板上已经做成安卓 + macOS 双系统，macOS（上游版）已经装好并且数据卷已经初始化。那一步的做法不在本仓库；要点是 `macos` 分区 843.40 GiB、macOS 的启动镜像放在 `recovery_b` 分区、安卓那半边不动。因为新的内核要沿用平板上已有的数据种子和根卷策略，这样系统卷、数据卷都不用重装。

## 4. 要准备的

### 机器和工具

| 东西 | 我用的 | 说明 |
|---|---|---|
| Mac | macOS 15.7，16 核，128 GB 内存 | 编译时满载，磁盘要留 60 GiB 以上 |
| Xcode | 26.3（17C529），装在 `~/Applications/Xcode-26`，系统默认仍是 16.4 | 26.4 起要求 macOS 26.2 以上，**26.3 是 macOS 15 上能装的最后一版**。上游云端构建用 26.6，幻梦作者用 27.3。用 26.3 会遇到第 6 节的三类问题 |
| Homebrew 包 | `dtc llvm lld cmake mtools ninja bison pkgconf rustup unifdef openssl@3 zstd glslang ipsw spirv-tools` | `llvm` 的预编译包从 ghcr.io 单连接下载经常断，见下面的办法 |
| Rust | 1.98.0 + `rust-src` | 幻梦编显卡插件的脚本写死了这个版本（`-Z build-std`）。`rustup toolchain install 1.98.0 --profile minimal --component rust-src` |
| Python | 3.13（要求 ≥ 3.11） | |
| 系统安装镜像 | `UniversalMac_27.3_26C5035r_Restore.ipsw`（27.2 GB） | 自己准备，不入库 |
| 原厂线刷包 | OS3.0.306.0.WNXCNXM | 只用到 `vendor_boot.img`（组装用）和 `recovery.img`（退路）。自己准备，不入库 |

装 Xcode 26.3 用的是 `xcodes install 26.3 --directory ~/Applications/Xcode-26`。`xcodes` 调 aria2 下载时可能报 `aria2c error: Name resolution failed`：aria2 自带的解析器不容错，换成一个包装脚本加 `--async-dns=false` 就好（[tools/hm/aria2c-sysdns](../tools/hm/aria2c-sysdns)）。

`brew install llvm` 下不动的话：`brew info --json=v2 llvm` 取预编译包地址，拿匿名 token，用 aria2c 多连接下到临时目录，校验后放进 `~/Library/Caches/Homebrew/downloads/`（文件名看 brew 日志里的 `.inc` 锁文件名），再 `brew install llvm lld`。

### 源码

- 幻梦源码 41 个仓库按清单摆到一个目录（我用 `~/src/unixnu-huanmeng`）：[tools/hm/hm_fetch.py](../tools/hm/hm_fetch.py)。
- **主仓里记的子模块锁定不是作者真正编的那份。** 作者构建时用 `--local-module` 把 5 个驱动换成更新的版本（ArmDTPlatform、QcomDwc3、GopFramebuffer、Ath12kWifi、QcomIris），另加 SoC 仓库里的平台包 Sm8550Platform。照做，不然跑的是旧驱动。其中 QcomIris 那个提交只在一个已关闭的合并请求分支上，要按 `pull/3/head` 取。
- 原来上游那套的源码和构建产物也留着：取外部源码时能整目录克隆过去（APFS 写时复制，不占空间）；固件、数据种子、根卷策略都从那里来。

### 网络

我这边 `github.com` 主站时通时断，`api.github.com`、`codeload.github.com` 和对象存储是通的；`raw.githubusercontent.com` 只有几 KB/s；`chromium.googlesource.com`（Mesa 的默认镜像）不通；`gitlab.com` 上的 linux-firmware 返回 403。所以：

- `hm_fetch.py` 每次联网前先探路，挑一个能应答的地址，只通过环境变量告诉 git（不改系统设置）。
- 能走接口的都走接口，逐个核对 sha256。
- Mesa 源码从 `gitlab.freedesktop.org` 按提交号取；无线网卡固件从原来的产物里解出来放上。

## 5. 适配：相对幻梦源码改了 12 处

全部在 [tools/hm/hm_adapt.py](../tools/hm/hm_adapt.py) 里，幂等，每一项都有断言，改完重新解析配置核对；`--check` 只核对不改，有没改到位的就报错。

| # | 改什么 | 为什么 |
|---|---|---|
| 1 | 分区几何：`[userdata]` 的起止扇区换成 `macos` 分区的真实起止（36649024 / 257741818） | 幻梦的是它自己的分区布局。填错会把数据写到别的分区 |
| 2 | 数据区大小 `data_gib` 210 → 820 | 同上 |
| 3 | 负载卷大小 `size_mib` 200 → 256 | 和原来那份一致（12-23 版已经是 256，脚本核对后跳过） |
| 4 | `skip_setup` false → true | 系统已经装好，不再走初始化 |
| 5 | 内存窗口 | 12-18 版是 9 GiB 专用窗口，要换成通用的；12-23 版已经是通用值，脚本会判断版本，新版不动 |
| 6 | 根卷分区名：`ShengUfs/RootLayout.h` 里找 `"userdata"` 改成找 `"macos"` | 双系统的分区名不一样 |
| 7 | 键盘盖属性：**保持 0xe4**（不采用上游 #195 的 0xdc） | 见第 9 节。这台的固件是 OS3.0.306.0，原厂充电模块用的就是 0xe4 |
| 8 | 根卷策略：设备仓 `scripts/policies/macos-27.3-26C5035r/` 里的 9 个文件换成原来构建的那 9 个 | 幻梦板级配置直接读这里的策略文件。不换的话，新内核不认平板上已装好的系统卷 |
| 9 | 内核编译目标定到 ARMv8.2（设备仓补丁序列末尾加一条本地补丁，由环境变量 `XNU_LOCAL_ARMV8_2=1` 打开） | Xcode 26.3 的 clang 默认按 ARMv8.0 编，内核源码要求 ARMv8.2 以上，否则直接 `#error`。**换到 Xcode 26.6 或更新后关掉它** |
| 10 | 13 个脚本里 `-Wno-unnecessary-virtual-specifier` 的后面加 `-Wno-error=unknown-warning-option` | 这个警告选项是新 clang 才有的，脚本写死了它又开了 `-Werror` |
| 11 | `patch-xnu-entry-probe.py`：内核入口后面的对齐填充，"必须全零"放宽成"全零或全是 NOP 指令"；空地的末端用到异常向量表为止 | Xcode 26.3 的汇编器不理会"对齐并填零"，一律填 NOP；它编出来的 panic 画面也比 26.6 的大十几字节，原定的空地差 6 字节放不下 |
| 12 | 16GB 机型两处（各带开关）：`--tune16g` 文件句柄上限 `kern.maxvnodes` 32768 → 98304；`--no-als` 去掉 `als=2` | 32768 是按 12GB 定的，Chrome、微信、Electron 多开时会顶满。`als=2` 有同机型用户报告它让 Wi-Fi 起不来，但**我这台开着 Wi-Fi 正常，所以最终版没去** |

第 9–11 项都是在补 Xcode 26.3 和云端 26.6 的差，不改编出来的内核的逻辑。能用 26.6 的话，这三项都不需要。

## 6. 构建

### 步骤

```bash
# 1. 取源码（清单见 tools/hm/）
python3 hm_fetch.py repos-sync.20261223.local.json ~/src/unixnu-huanmeng --jobs 6
# 2. 选配置、取外部源码
bash hm_build.sh fetch
# 3. 适配 + 组装构建树 + 把编到一半才会下载的输入提前取好并核对
HM_TUNE16G=1 bash hm_build.sh tree
# 4. 编内核和负载（断网跑），机器满载
HM_TUNE16G=1 bash hm_build.sh build
# 5. 核对负载 → 与原固件组成一对 → 做 recovery 镜像
bash hm_finish.sh hm23d
```

第 4 步实际执行的是幻梦自己的构建命令，加了作者用的那些参数（`--local-module` 和 `--kernel-arg` 都是每个值单独一项）：

```
./unixnu build kernel payload --os macos-27 --data-ramdisk <原来的 data.dbr> \
    --local-module ArmDTPlatform=<deps/ArmDTPlatform> --local-module QcomDwc3=<deps/QcomDwc3> \
    --local-module GopFramebuffer=<deps/GopFramebuffer> --local-module Ath12kWifi=<deps/Ath12kWifi> \
    --local-module QcomIris=<deps/QcomIris> --local-module kit:Sm8550Platform=<SoC 仓的 kits/Sm8550Platform> \
    --kernel-arg dp=3 --kernel-arg gpu-acd=1 --kernel-arg gpu-ifpc=1 --kernel-arg aks-keybag=0
```

**`aks-keybag=0` 必须加。** 12-23 版的板级默认是 1，它会让钥匙串换一种包装格式，旧镜像读不了，出问题就退不回原来的系统。追加的参数会顶掉板级的同名项。

### 编到一半会自己联网的地方

构建脚本里有十来处要下载东西，不断网的话会在编到一半时卡在慢线路上。我把它全找出来，提前取好放进各脚本真正读取的缓存目录（[tools/hm/hm_precache.py](../tools/hm/hm_precache.py)），然后**给 build 阶段断网**，漏了哪个输入当场报错：

| 在哪 | 下什么 |
|---|---|
| `fetch-adreno-inputs.py` | 24 个 Linux 源文件、1 个 Mesa 文件、3 个显卡固件 |
| `fetch-sheng-dts.py` | 设备树源码的包含闭包（39 个文件） |
| `build-gop-legacy-display-27.py` | `IONetworkingFamily-188`（git clone） |
| `build-native-metal-plugin.py` | Mesa 源码、6 个 Python 包、Rust 依赖包；**另外 `-Z build-std` 还要取标准库自己那层的 13 个依赖包**，它们不在插件的 `Cargo.lock` 里 |
| `Ath12kWifi/tools/fetch-sources.py` | Linux 稳定树、FreeBSD、wpa_supplicant 源码包 |
| `QcomIris/tools/fetch-sources.py` | 4 个 Linux 文件 |
| `QcaBluetooth/tools/prepare-linux.py` | 2 个固件源文件 |
| `prepare-xnu-source.py` | XNU 新版里删掉的 26 个公开头文件 |

### 七次开编

从第一次开编到编完约 70 分钟，其中六次是失败后重开。除了第 1 次是我漏了一个输入，其余都是 Xcode 26.3 和云端 26.6 的差。

| 次 | 死在哪 | 原因 | 处理 |
|---|---|---|---|
| 1 | 第一步显卡插件 | 断网后 `cargo build -Z build-std` 取不到标准库那层的 13 个依赖包 | 先联网取一次：`RUSTC_BOOTSTRAP=1 cargo +1.98.0 fetch -Z build-std=std,panic_unwind --manifest-path NativeMetal/Cargo.toml` |
| 2 | 内核 `osfmk/kern/sched_clutch.c:5462` 报 `#error "Expecting CAS implementation of os_atomic_rmw_loop()"` | 26.3 的 clang 默认 ARMv8.0，26.6 默认 ARMv8.2 以上（对照云端编出来的内核反汇编坐实） | 适配第 9 项。编完后对比原子指令的数量和种类，与云端那份同类 |
| 3 | 第一个组件 ArmDTPlatform：`unknown warning option '-Wno-unnecessary-virtual-specifier'` | 新 clang 才有的选项，脚本写死并带 `-Werror` | 适配第 10 项，先改了 4 个脚本 |
| 4 | 组件 ShengUfs，同样的错 | 上一步漏了写在一行里的写法 | 不限引号重新找全，共 13 个脚本 |
| 5 | 内核已编完；负载第一步 `patch-xnu-entry-probe.py`：`Padding at … is not empty` | 26.3 的汇编器把 `.align 12, 0` 填成 NOP，云端填零 | 适配第 11 项 |
| 6 | 同一个脚本：`panic screen is 0xa36 bytes …`，空地差 6 字节 | 26.3 编出来的 panic 画面比 26.6 的大十几字节 | 适配第 11 项的后半 |
| 7 | 成功 | | |

每次失败都是在"编译选项"或"占位空间"这一层，没有改内核的逻辑。改了第 11 项的脚本后，先在临时副本上用和真实构建相同的环境单独试跑，核对了入口两处跳转、开 MMU 的那一处、向量表头一个字没动，才正式重编。

增量重编很快：只重编电池驱动所在的那批目标文件并重新链接，XNU 不重编，约 2–3 分钟。

## 7. 核对与做镜像

`hm_finish.sh` 一条龙，任何一步核对不过就停、不留成品：

1. **核对负载**（[tools/hm/hm_verify.py](../tools/hm/hm_verify.py)）：
   - 文件齐全；
   - 内核里的公钥是原来那把，OS、SystemOS、App 三个根卷的签名头与原来一致并验签通过——这保证新内核认平板上已装好的系统卷；
   - 数据种子与原来逐字节相同；
   - 内核里编进去的数据卷编号是这台平板的，不是幻梦仓库的默认值；
   - 启动参数的条数和字节数（上限 1000 字节），逐条与"板级配置 + 追加的 4 项"比对；`aks-keybag=0` 硬检查；
   - 开机时内核会写进 macOS 数据区的"附加件"，与原来逐个路径对比，单列新增的开机自启服务（这次是 0 个）。
2. **组成一对**（[tools/hm/hm_assemble.py](../tools/hm/hm_assemble.py)）：负载的 FAT 卷按 `UNXNFAT1` 打包（1 MiB 一块、各自用 TianoCompress 压缩），装进原厂 `vendor_boot` 的内存盘槽；固件那半原样。自测的办法：拿云端编出来的 `mc` 那份负载当输入，出来的文件与云端拆出来的那份逐字节相同。
3. **做 recovery 镜像**：`make_recovery_v1` → `make_variant --kind regionfull` → `wrap_avb`，recovery 分区的镜像有四条硬规则：头版本必须小于 3；必须包成整分区的 AVB 镜像；内核段后面要放原厂 `vendor_boot` 的整段设备树区，只放一棵会被引导程序原地拒绝；v1 头的 `recovery_dtbo` 段放原厂 dtbo 表本体。签名数据全零，没法重签，引导程序会报签名不符，解锁状态放行。

`TianoCompress` 要自己编（edk2 的 BaseTools）：

```bash
git clone --filter=blob:none --no-checkout --depth 1 https://github.com/tianocore/edk2
cd edk2 && git sparse-checkout set BaseTools/Source/C MdePkg/Include && git checkout
make -C BaseTools/Source/C TianoCompress
```

编出来的压缩器压没改过的块，结果与云端当初压出来的逐字节相同。

## 8. 上机

上机就是下面这几条 fastboot 命令，按顺序来。**往平板发任何东西之前都要当场确认。**我当时在外面套了一层自己写的、带只读核对的包装脚本，那个脚本不在本仓库。

```
fastboot getvar unlocked                     # 应为 yes
fastboot getvar current-slot                 # b
fastboot getvar partition-size:recovery_b    # 0x6400000，正好等于镜像大小
fastboot reboot bootloader
fastboot boot recovery-v1r-16gb-<标签>.img   # 临时启动，只进内存，不写分区
    …在平板上验证…
fastboot flash recovery_b recovery-v1r-16gb-<标签>.avb.img
fastboot reboot                              # 普通重启。出 corrupt 画面后 30 秒内短按电源，进安卓
```

刷完之后进 macOS 用"关机后按住电源 + 音量上"，**不要用 `fastboot reboot recovery`**（我当时用了，见 9.7）。

时间线（Mac 上的时钟）：

| 时间 | 事 |
|---|---|
| 17:41 | 平板进 fastboot，`check` 通过（已解锁、当前槽 b、`recovery_b` 分区 104,857,600 字节正好等于镜像大小、电池 4388 mV、镜像校验值对上） |
| 17:42 | 临时启动第一版 `hm23`，进桌面。**幻梦分支第一次在这台平板上跑起来** |
| 17:48 | 读数：内核版本串是本机编的、开机参数 65 条、低功耗模式的持久设置还在、Wi-Fi 和声音正常 |
| 18:1x | 充电问题定位（第 9 节），改回 0xe4 重编出 `hm23b` |
| 20:28 | 正式版 `hm23d` 编完、核对通过（设备仓同步到分支头，加了文件句柄上限） |
| 20:46 | 临时启动 `hm23d`，进桌面稳跑 |
| 22:25 | 读数核对是在跑 `hm23d`：`kern.maxvnodes` 98304、`hw.pagesize` 16384、`hw.memsize` 16,066,887,680、显示和显卡计数器无错 |
| 22:54:54 | `flash`：刷进 `recovery_b`，2.4 秒 |
| 22:55 | 用了 `fastboot reboot recovery`，从 `recovery_b` 启动。**这一步埋了 9.7 的坑** |
| 22:59 | 核对：跑的是 `hm23d` |

几件要知道的：

- **临时启动不是无副作用的。** 它不写分区、重启就回到原来的系统，但照样使用平板上真实的数据分区；新内核在开机时会把它的附加件和服务文件写进 macOS 数据区，退回旧内核之后这些文件还在（这次新增的开机自启服务是 0 个）。
- **进 fastboot**：关机后按住电源 + 音量下。在 macOS 里点"关机"也会直接进 fastboot。
- **解锁后的平板会出现 "device is corrupt" 画面，30 秒内短按一下电源键**，不按会自动关机。
- `reboot-bootloader` 发完之后，**要等设备数先掉到 0、再回到 1 并且 `getvar product` 能应答，才能发下一条**。旧的枚举会在命令返回后继续存在 1–2 秒，第一次我等得太急，启动命令在脚本的设备检查处自己停了。
- 起不来就长按电源 10–15 秒强制重启，回到安卓。退路是把前一天的镜像刷回 `recovery_b`。

## 9. 上机之后的问题

### 9.1 装着键盘盖时认不出新插的充电器

上游 [#195](https://github.com/UniXNU/UniXNU-sheng/pull/195) 报过：装着键盘盖时，新插上的 USB-C 充电器检测不到；不动线、只把盖子取下来，立刻认出；装回去不影响已经建立的充电。修法是把充电路径发给电池管理的"盖子状态"属性从一个值改成另一个值。

我在第一版 `hm23` 里照搬了这个修法（0xe4 → 0xdc），结果**在这台平板上是反的**：装着盖子插 67W 充电器，口管理器的读数和没插时逐字段相同，一个插入事件都没有；取下盖子就开始充电，装回去也能继续充。

原因：从这台的原厂线刷包（OS3.0.306.0）的 `vendor_boot` 内存盘里取出充电模块 `qti_battery_charger.ko` 反汇编，它发给电池管理的就是"操作码 0x51 + 属性 0xe4"，和幻梦、上游原来的写法一样。按 #195 的说明，0xdc 是给 OS1.0.1.0 固件的。

处理：适配第 7 项改成"保持 0xe4"，重编出 `hm23b`。

**还没验证的**：`hm23b` 和最终版 `hm23d` 上，"装着盖子插 67W"没有直接测过——读数的时候盖子装着、插的是电脑的 USB 口。**换固件版本的人先看自己线刷包里是哪个值，别照抄。**

### 9.2 文件句柄上限

幻梦按 12GB 定的 `kern.maxvnodes` 是 32768。同机型另一位用户的记录里，Chrome、微信、Electron 多开时文件句柄顶满、开文件全被卡住，他调到了 98304。最终版用适配第 12 项改成 98304。

上机看到的：开机 6 分钟 `kern.num_vnodes` 就到了 94,000 左右（上限 98,304），而真正被进程打开的文件只有几千个——大部分是可回收的缓存句柄。旧上限 32768 下同样的用法早就顶满了。它是不是"Chrome 播一会儿视频后卡住"的来由，没有证实。

### 9.3 Chromium/Electron 应用花屏

Chrome 和 ZCode 里随机出现白色、黑色小方块，鼠标一动或一放视频就出。12-24 定位到显卡驱动 NativeMetal 的 FastSync，给应用设 `NATIVE_METAL_DISABLE_FAST_SYNC=1` 即消，见 [chromium-flicker.md](chromium-flicker.md)。在 Chrome 里关"图形加速"也有效，但会卡。

### 9.4 没有真睡眠

这版的启动参数里没有 `platform-sleep=1`，内核里的睡眠入口直接返回。合盖、短按电源只熄屏，和换之前一样。幻梦的文档说真睡眠只在作者的 12GB 机器上验证过，8GB 机器睡下去 1 秒就被唤醒。要试得另做带这个参数的负载，先临时启动。

### 9.5 合盖后屏幕每秒闪一下

合上盖子后拍了一段 4.7 秒的视频，逐帧量亮度：每 1.000 秒暗一次，每次约 0.1 秒。驱动里合盖检测用的霍尔传感器是每秒轮询一次，对得上，但没有证实。换底座之前就有，没解决。

### 9.6 其他

- 开机头一两分钟负载 20–28，几分钟后降到 4。
- 开机后 `ReportMemoryException` 被反复拉起、占满一个核（开机 3 分钟时看到），一个多小时后已经不在了。
- 时区默认是美国太平洋时间，要自己改。
- 满载时大核到 97°C。
- 遇到过"Chrome 播一会儿视频后卡住"，没有单独量过。

### 9.7 用了 `fastboot reboot recovery` 之后进不了安卓

刷完 `hm23d` 那天晚上（22:55），我用 `fastboot reboot recovery` 让平板从 `recovery_b` 启动来验证。这条命令会往 misc 分区写一个"下次进 recovery"的标记，macOS 不会清它。结果第二天每次开机都直接进 macOS，安卓进不去。安卓分区和启动标记都没坏，只是轮不到它启动。

修法（12-24 做过，前后几分钟）：

1. 平板进 fastboot。在 macOS 里点"关机"就会直接进 fastboot。
2. 把 `recovery_b` 临时刷回原厂的 `recovery.img`，然后 `fastboot reboot`。
3. 标记还在，平板进原厂 recovery 的菜单。用音量键选"重启设备"，电源键确认。**别选"清除数据"。** 原厂 recovery 退出时把标记清掉。
4. 出橙色的 "device is corrupt" 画面，30 秒内短按电源键，进安卓。
5. 再进 fastboot，把 `hm23d` 刷回 `recovery_b`，`fastboot reboot`，同样在 corrupt 画面按电源进安卓。

以后进 macOS 一律用"关机后按住电源 + 音量上"，按键进 recovery 不写 misc。从 macOS 回安卓：点"重新启动"或"关机"进 fastboot，再长按电源约 10 秒强制重启，出 corrupt 画面按电源。

### 9.8 微信一启动就崩

微信 4.2.1 用 `open -a` 启动，启动后几秒到二十几秒 SIGSEGV，`pc = 0`；从访达双击启动正常。原因是启动服务在平板上把 `/Applications` 下的应用登记成 `/System/Volumes/Data/Applications/…`，微信的加载器对这种写法敏感，其他应用不受影响。和原生 Mac 逐项对照过，十个路径接口两边相同，只有启动服务登记的写法不同。现在的用法、对照数据、还没解决的，见 [wechat-launch-crash.md](wechat-launch-crash.md)。

### 9.9 菜单栏温度显示

给这台平板写了一个 206 行的小程序 ShengThermal：菜单栏显示最热的 CPU 簇温度，下拉看 8 个分区和电池温度。数据来自内核的 `kern.unixnu_disp_diag` 和 `kern.unixnu_charger_diag`，只读，不做控制。源码和说明在 [tools/thermal/](../tools/thermal/README.md)。

## 10. 没解决的、没验证的

- 合盖闪屏。
- 真睡眠。
- 最终版上装着盖子插充电器。
- Chrome 播放视频卡住。
- "点设置慢半拍"换底座之后没有专门量过。用下来的感觉是比之前跟手。
- 幻梦 12-23 版的固件没核实、没用；第二扫描层（`kern.unixnu_dpu_layers`）没试。
- 用 Xcode 26.6 原样重编一遍、和本地改动的版本做对比，没做。

## 11. 版本对照

| 代号 | 是什么 | 上机情况 |
|---|---|---|
| `k` | 纯上游主线（12-23 00:34 云端编） | 没上机 |
| `m` | 前一天的镜像，只往负载里加 `gpu-dcvs-boost-ms=1000`、`gpu-dcvs-hid-boost=1` | 没上机 |
| `mc` | 上游底座 + 充电修复 + 那两个参数（12-23 13:41 云端编） | 没上机 |
| `hm23` | 幻梦 `huanmeng/20261223`（设备仓 `fe8508af`）+ 适配，键盘盖 0xdc | 17:42 临时启动，进桌面 |
| `hm23b` | `hm23` 改回键盘盖 0xe4 | 没上机 |
| `hm23c` | `hm23b` + 文件句柄 98304 − `als=2` | 没上机 |
| **`hm23d`** | 设备仓同步到分支头 `d076e96b`（多 2 个提交：外接 DP 重新训练、"关于本机"显示芯片名）+ 键盘盖 0xe4 + 文件句柄 98304，保留 `als=2` | 20:46 临时启动；**22:54 刷进 `recovery_b`，现役** |

`hm23d` 的两个文件：

| 文件 | 字节 | sha256 |
|---|---|---|
| `recovery-v1r-16gb-hm23d.img`（临时启动用，不包签名） | 89,718,784 | `b1e2aed90a448c64e3f232e0666bce2999863469e0ff26835086972370484dc7` |
| `recovery-v1r-16gb-hm23d.avb.img`（刷进 `recovery_b` 的） | 104,857,600 | `b4978d6b9a251333c54e64e6a57aa485799a6e9b6d2ba8352847b0898083a1ed` |

每次构建签名策略都是新生成的，**别人重新构建得到的哈希不会一样**，这张表只用来确认"我说的是哪一份文件"。

## 12. 云端构建为什么用不了

记在这里，给遇到同样情况的人。

- **fork 的 GitHub Actions 会被自动停用。** 现象：`gh workflow run` 报 `HTTP 422: Actions has been disabled for this repository`，而设置接口显示的是启用。网页上 Actions 页的原话是 "Workflows are not currently being run on this fork due to the scale of GitHub Actions usage. A repository maintainer can choose to re-enable these."。要在网页上点一次恢复，接口查不到也改不了。
- **macOS arm64 的托管机器经常排不到。** 排队 15 分钟后被取消，作业附注 "The job was not acquired by Runner of type hosted even after multiple attempts"。多开分支多发一份等于多一张排队票；拿到机器后把其余排队的取消。
- 那天云端最终编出了保底的 `mc`，但决定换幻梦之后，适配补丁多、要反复改，在本机编更直接。

## 13. 工具

都在 [tools/hm/](../tools/hm/)，用法见各文件开头的说明。它们是 12-23 当天在本机实跑的那一套，路径按我的目录写，换机器要改。

| 文件 | 干什么 |
|---|---|
| `hm_fetch.py` | 按清单把 41 个仓库摆到一个目录，每仓检出锁定的提交；联网前探路 |
| `repos-sync.20261223.local.json` | 清单：各 fork 的 `huanmeng/20261223` 分支头 + 主仓记的子模块锁定 |
| `hm_adapt.py` | 第 5 节的 12 处适配；`--check` 只核对 |
| `hm_precache.py` | 把编到一半才会下载的输入提前取好并核对 |
| `hm_build.sh` | `fetch` / `tree` / `build` / `status` 四个阶段，每阶段在独立进程里跑，build 阶段断网 |
| `hm_verify.py` | 核对负载（公钥、签名头、种子、数据卷编号、启动参数、附加件） |
| `hm_assemble.py` | 负载装进原厂 `vendor_boot` 的内存盘槽，与原固件凑成一对 |
| `hm_finish.sh` | 编完以后一条龙：核对 → 组装 → 做 recovery 镜像 |
| `after_local.sh` | 做 recovery 镜像的三步（v1 → regionfull → AVB） |
| `payload_args.py` | 只改负载里 `unixnu.toml` 的开机参数，不重编（做 `m` 时用的） |
| `local_build.sh` | 上游 `macos-lab` 流程的本机版，按云端工作流逐步翻译；换底座之前写的 |
| `aria2c-sysdns` | `xcodes` 下载用的 aria2 包装脚本 |

## 14. 相关记录

- 幻梦分支：[zus12873/unixnu-huanmeng](https://github.com/zus12873/unixnu-huanmeng)（编排层、`manifest/repos-sync.json`、各报告）
- 上游主线：[UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)、[UniXNU/NativeMetal](https://github.com/UniXNU/NativeMetal)
- 同机型其他人的记录：[meqinxi-hub/mi6spro](https://github.com/meqinxi-hub/mi6spro)（参数包与 16GB 说明）、[EzhyCc/UniXNU-sheng](https://github.com/EzhyCc/UniXNU-sheng) 的 `project-management` 分支（16GB + 1TB，开机菜单方案）
- 上游议题与请求：#195（键盘盖挡充电）、#256（16GB 机型的几条反馈）、#269（内嵌负载启动失败）、#276（系统设置卡）

## 附：`hm23d` 的开机参数

负载里 `EFI/UniXNU/unixnu.toml` 的 `xnu` 条目，65 项、951 字节（上限 1000）。前 4 项是构建时追加的，其余 61 项来自幻梦的板级配置，再加上 `kern.maxvnodes=98304` 写在负载里的设备树里。没有 `platform-sleep`。

```
dp=3 gpu-acd=1 gpu-ifpc=1 aks-keybag=0 debug=0x14e kt_fixed_zones=120 -no_slto_panic
use_contiguous_hint=0 native-source-storage=1 native-ufs-root=1
offline-mobile-graphics-load=1 offline-mobile-graphics-client=1 offline-legacy-register=1
offline-legacy-gop=1 offline-legacy-unit-scale=2 offline-legacy-pm=1 offline-legacy-validate=1
offline-legacy-transfer=1 offline-legacy-phase=4 offline-key-events=1 aks=1 aks-sls=3
aks-data-identity=2 offline-hid-input=1 offline-hid-home=1 touch=4 touch-hid=1 touch-split=1
buttons=1 keyboard=1 log=1 smp=1 armcpu-spi-ipi=1 armcpu-self-ipi=1 data-persist=2 backlight=1
cpufreq=4 dpu-scanout=2 dpu-ubwc=2 dpu-vblank=1 no-lc=1 vsync=120 vsync-fixed=1 usb=1 adsp=2
audio=4 wifi=5 apfs-boot-shim=1 ethernet=1 bluetooth=1 awdl=1 als=2 fb-half=2 gpu-power=9
gpu-metal=1 fb-gpu=1 fb-bgra=1 gpu-dcvs=1 gpu-addon=1 timebase-hz=24000000 ca-triple-buffer=1
uefi-watchdog=1 vm_compression_limit=163840 ci-mps=0 fingerprint=1
```

开机菜单的另外三项：`install`（Initialize macOS Data and boot，确认后追加 `data-reset=1`，会清数据）、`reset`、`shutdown`。

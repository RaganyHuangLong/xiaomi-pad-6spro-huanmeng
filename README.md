# 小米平板 6S Pro（sheng，16GB）安卓 + macOS 双系统：换用 UniXNU 幻梦分支的完整记录

2026-12-23，在一台 **16GB + 1TB、安卓 OS3.0.306.0.WNXCNXM、引导程序已解锁** 的小米平板 6S Pro 上，把 macOS 27.3 的内核、驱动和后台服务从上游 `macos-lab` 底座换成了幻梦分支（`huanmeng/20261223`），在本机从源码编出来，刷进 `recovery_b` 分区。12-24 定位了 Chromium/Electron 应用的花屏并找到绕过；同一天查清了微信一启动就崩的原因，另外有一个给这台平板写的菜单栏温度显示小程序。

本仓库只放**我做出来的东西**：这一段的记录，和在本机实跑过的脚本。不含任何系统镜像、苹果 IPSW、小米线刷包，也不含上游代码。

**范围**：这里只有"换到幻梦分支"这一段。之前做成双系统、装上游版的那一步不在本仓库，记录里只交代了前提。

## 现在的样子

| 位置 | 内容 | 怎么进 |
|---|---|---|
| b 槽 | 安卓，原厂，没动过 | 正常开机 |
| `recovery_b` 分区 | 幻梦分支的 macOS 启动镜像（本机构建，代号 `hm23d`） | 关机后按住 **电源 + 音量上**。不要用 `fastboot reboot recovery`，见下面"怎么进两个系统" |
| `macos` 分区 | 843.40 GiB | — |
| `userdata` | 128 GiB，安卓 | — |

已知问题：Chromium/Electron 应用花屏（有绕过）、微信经启动服务启动会崩而从访达启动正常（原因查清，平台没修）、没有真睡眠、合盖后屏幕每秒闪一下、在 macOS 里点"关机"会进 fastboot。细节见 [docs/huanmeng-switch.md](docs/huanmeng-switch.md) 第 0 节和第 9 节，微信的见 [docs/wechat-launch-crash.md](docs/wechat-launch-crash.md)。

## 怎么进两个系统

- **进安卓**：正常开机。解锁后的平板会先出橙色的 "device is corrupt" 画面，**30 秒内短按一下电源键**，不按会自动关机。
- **进 macOS**：在关机状态下按住 **电源 + 音量上**。
- **从 macOS 回安卓**：在 macOS 里点"重新启动"或"关机"，平板会进 fastboot。在 fastboot 界面长按电源键约 10 秒强制重启，出 corrupt 画面后照上面按电源。连着电脑的话也可以用 `fastboot reboot`。
- **不要用 `fastboot reboot recovery` 进 macOS。** 它会往 misc 分区写一个"下次进 recovery"的标记，macOS 不会清掉，之后每次开机都进 macOS，安卓进不去。我自己踩过一回，修法见主记录第 9.7 节。

## 目录

| 文件 | 内容 |
|---|---|
| [docs/huanmeng-switch.md](docs/huanmeng-switch.md) | 主记录：为什么换、幻梦和上游差在哪、总体做法、要准备什么、16GB 机型的 12 处适配、七次开编各死在哪、核对与做镜像、上机时间线、上机后的问题、没解决的事、各版本对照 |
| [docs/chromium-flicker.md](docs/chromium-flicker.md) | Chromium/Electron 花屏：现象、复现方法、对照数据、原因（显卡驱动 NativeMetal 的 FastSync）、解法、性能代价 |
| [docs/evidence/chromium-flicker/](docs/evidence/chromium-flicker/) | 花屏对照的原始记录、性能数据，以及提给幻梦仓库的议题正文 |
| [docs/wechat-launch-crash.md](docs/wechat-launch-crash.md) | 微信一启动就崩：取决于用哪条路径启动。现象、哪些启动方式会崩、原因（启动服务在平板上把应用登记成物理路径）、和原生 Mac 的逐项对照、现在的用法、怎么彻底解决、没验证的 |
| [docs/evidence/wechat-launch-crash/](docs/evidence/wechat-launch-crash/) | 对照程序在原生 Mac 和平板上的完整输出，平板上各应用的登记路径和运行中进程的路径 |
| [tools/pathcheck/](tools/pathcheck/) | 路径对照程序：同一个文件的两种写法问十个系统接口，再问启动服务。只读。用法见 [tools/pathcheck/README.md](tools/pathcheck/README.md) |
| [tools/thermal/](tools/thermal/) | 菜单栏温度显示 ShengThermal（这台平板上写的）：源码、启动项、构建、安装、卸载。只读显示，不做控制。见 [tools/thermal/README.md](tools/thermal/README.md) |
| [tools/hm/](tools/hm/) | 换幻梦分支用的一套脚本：取源码、适配、预取输入、本机编内核和负载、核对、组装、做 recovery 镜像。用法见 [tools/hm/README.md](tools/hm/README.md) |
| [tools/flicker/](tools/flicker/) | 花屏的复现与对照脚本。用法见 [tools/flicker/README.md](tools/flicker/README.md) |

## 读之前

- **只在这一台上验证过**：16GB + 1TB，固件 OS3.0.306.0。幻梦分支的作者是 12GB 机型。别的内存组合、别的固件版本，先看主记录第 5 节的适配表，尤其是键盘盖充电那一项——换固件版本的人要自己看线刷包里的值，别照抄。
- **刷机有风险**，前提是引导程序已解锁（解锁会清数据）。退路是刷回原来的 `recovery_b` 镜像，见主记录第 8 节。
- **镜像不提供**。记录里的校验值只用来确认"我说的是哪一份文件"；别人重新构建得到的哈希不会一样。
- 脚本里的路径是按我的目录写的，换机器要改。

## 相关

- 幻梦分支：[zus12873/unixnu-huanmeng](https://github.com/zus12873/unixnu-huanmeng)
- 上游：[UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)、[UniXNU/NativeMetal](https://github.com/UniXNU/NativeMetal)
- 提给幻梦仓库的议题：[zus12873/unixnu-huanmeng#4](https://github.com/zus12873/unixnu-huanmeng/issues/4)（花屏的定位与绕过）、[#5](https://github.com/zus12873/unixnu-huanmeng/issues/5)（微信一启动就崩：取决于用哪条路径启动）

# Chromium/Electron 应用花屏：原因、复现、解法（2026-12-24）

**结论**：Chrome、ZCode（Electron）里随机出现的白色/黑色小方块，来自显卡驱动 NativeMetal 的 FastSync 路径（相邻绘制之间省掉一部分等待和缓存清理/失效的快速同步）。给应用设环境变量 `NATIVE_METAL_DISABLE_FAST_SYNC=1` 之后不再出现，实测性能代价可以忽略。具体是哪一条代码路径丢的数据，没有定位到。

全部数据来自 2026-12-24 上午在同一台平板上做的对照，原始记录在 [evidence/chromium-flicker/](evidence/chromium-flicker/)，用的脚本在 [tools/flicker/](../tools/flicker/)。

## 1. 环境

| 项 | 值 |
|---|---|
| 机器 | 小米平板 6S Pro（sheng，SM8550，Adreno 740，16 GB） |
| 系统 | macOS 27.3，原生 16 KB 页（`sysctl hw.pagesize` 为 16384） |
| 底座 | 幻梦分支 20261223 版，本机构建；构建清单里 UniXNU `cc2d2cff`、UniXNU-sheng `d076e96b`、NativeMetal `40ca63f` |
| 应用 | Chrome 159.0.8154.113；ZCode（Electron） |
| 显示 | 1524×1016 点，2 倍缩放 |
| 显卡、显示相关的启动参数 | `gpu-acd=1 gpu-ifpc=1 dpu-scanout=2 dpu-ubwc=2 dpu-vblank=1 vsync=120 vsync-fixed=1 fb-half=2 gpu-power=9 gpu-metal=1 fb-gpu=1 fb-bgra=1 gpu-dcvs=1 gpu-addon=1 ca-triple-buffer=1` |

## 2. 现象

- 出现在 Chrome 和 ZCode（Electron）里。别的应用没有系统测过。
- 触发条件（使用中的观察）：鼠标移动之后，或者播了一会儿视频之后。
- 坏块的样子（08:43 抓到的一次现场）：
  - 只出现在**刚合成出来的那个合成层**里。这次是抖音网页版消息面板的"会话列表"滚动层（页面坐标 1177,165，334×642）。面板标题、搜索框、页面左边都正常。
  - 形状是实心小矩形：白色为主，也有纯暗的。宽 8、高 4 或 8 个截图像素，位置按 16×4 的格子对齐，约占这一层 16×4 格子的 10%。
  - 位置每次不同：两次花屏的坏块位置重合率约 10%。
  - 是静止的：连拍 3 张，一个像素都不变。
  - 内容一重画就恢复。
- 三条排除：
  - 单独截这个窗口（`screencapture -l <窗口号>`）和截整屏一模一样 → 坏块在 Chrome 显卡进程画出来的内容里，不是系统合成、也不是屏幕直出的问题。
  - 页面的 DOM 里就是普通元素，没有隐藏的水印层之类。
  - 驱动的显示、显卡计数器（`sysctl kern.unixnu_disp_diag`）全程零报错（`err=0x0`、`mapfail=0`、`ffail=0`）。

## 3. 复现方法

不碰自己的 Chrome，另起一个用独立配置目录的测试 Chrome：

1. 测试 Chrome 带调试口启动：`--user-data-dir=/tmp/hm-chrome-test --remote-debugging-port=9333`，打开抖音网页版并登录一次。登录状态存在配置目录里，重启浏览器不丢；不登录就没有消息面板，复现不了。
2. 通过调试接口（CDP）反复"关闭消息面板 → 打开消息面板"，每轮等 2.5 秒，抓一张页面画面（`Page.captureScreenshot`）。
3. 数"会话列表"区域里的坏块：宽正好 8、高 4 或 8、纯白实心的连通块。超过 30 个记为这一轮花了。
4. 一组 16 轮。对照组花 4–16 轮（25%–100%）。

两个细节：

- 面板的关闭按钮和"消息"入口每次按页面元素现找。按坐标盲点会点错，点到旁边的"展开"按钮。
- 脚本在 [tools/flicker/](../tools/flicker/)，用法见里面的 README。

## 4. 对照数据

每组：保留登录状态重启测试 Chrome（带一个变量）→ 关开面板 16 轮 → 数花了的轮数。环境变量用 `open --env` 传给 Chrome，并核实过确实进了显卡进程（`ps -wwE -o command= -p <显卡进程 pid>`）。

**第一批（08:55–09:14；09:16 才锁屏，各组都在锁屏之前）**

| 配置 | 花屏轮数 |
|---|---|
| 对照（不加任何开关） | 11/16；重启后再跑 11/16；最早一次 10/16 |
| Chrome `--disable-gpu-rasterization`（关显卡光栅化） | 11/16 |
| `NATIVE_METAL_DISABLE_UBWC=1`（关带宽压缩） | 8/16 |
| **`NATIVE_METAL_DISABLE_FAST_SYNC=1`** | **0/16** |
| Chrome `--disable-lcd-text`（关次像素文字） | 8/16 |
| `NATIVE_METAL_FORCE_SYSMEM=1` | 12/16 |
| `NATIVE_METAL_PREFER_SYSMEM_1X=1` | 14/16 |

记录：[batch1.log](evidence/chromium-flicker/batch1.log)、[A0-control.log](evidence/chromium-flicker/A0-control.log)、[t2.log](evidence/chromium-flicker/t2.log)、[B3-NM_DISABLE_FAST_SYNC.log](evidence/chromium-flicker/B3-NM_DISABLE_FAST_SYNC.log)。

**第五批（10:02–10:20；每组开跑和收尾都核对了屏幕没锁，对照组与候选交替）**

| 配置 | 花屏轮数 |
|---|---|
| 对照① | 16/16 |
| `NATIVE_METAL_SPLIT_ALL_BARRIERS=1` | 13/16 |
| 对照② | 10/16 |
| **`NATIVE_METAL_DISABLE_FAST_SYNC=1`** | **0/16** |
| 对照③ | 10/16 |
| `NATIVE_METAL_DISABLE_SCOPED_EVENT_SIGNAL=1` | 10/16 |
| 对照④ | 4/16 |
| `NATIVE_METAL_DISABLE_FAST_CCU_BARRIER=1` | 10/16 |

记录：[batch5.log](evidence/chromium-flicker/batch5.log) 和同目录的 `V1`–`V8` 逐轮记录。

**按平时方式启动再验一次（10:36–10:39）**：不加 `--env`，环境变量由第 6 节的启动项提供 → 0/16（[w1.log](evidence/chromium-flicker/w1.log)、[W1-gui-env.log](evidence/chromium-flicker/W1-gui-env.log)）。

**结论**：关 FastSync 总开关的三次都是 0/16（合计 0/48），紧挨着的对照组都在花；其余开关都没有让花屏消失。

## 5. 原因分析

### 由对照数据确定的

- 坏在"把各层合成到一起"这一步。关掉显卡光栅化（改用 CPU 画）照样花，关次像素文字照样花 → 不是光栅化，不是文字渲染。
- 关带宽压缩照样花，`FORCE_SYSMEM`、`PREFER_SYSMEM_1X` 照样花 → 不是 UBWC，不是这两条渲染路径。
- 只有 FastSync 总开关能让它消失。
- 坏块按 16×4 对齐、静止、位置随机、重画即好 → 像是某一步该做的缓存清理/失效被省掉了：采样到了内存里的旧数据，之后缓存行回写，所以重画就好了。

### 推断，未证实

FastSync 打开时，屏障要不要清缓存依赖驱动自己的"脏域跟踪"（`dirty_domains_`）。推断是某次颜色输出写入没有记进去，后面采样这块内容之前没有清 CCU 缓存（驱动注释里写的 "16x4 cache lines"），于是采到旧数据。具体漏在哪一条路径，没有找到。

### 源码位置（NativeMetal `40ca63f`，`cpp/pm4-a740/src/ib_writer.cpp`）

| 行 | 内容 |
|---|---|
| 15–21 | `fast_sync_disabled()`：读 `NATIVE_METAL_DISABLE_FAST_SYNC` |
| 1021–1024 | `emit_a740_uche_coherent_barrier()`：开关打开时退回完整的 `emit_a740_barrier(true, true, true)` |
| 1446–1449 | `emit_a740_barrier_ex()`：`fast_sync = !fast_sync_disabled()`，下面的快速路径都以它为前提 |
| 1504 | Fast Path A（Compute/SP → SP） |
| 1559 | `cs_to_cs_buf`：CS → SP 的纯缓冲屏障只发 WFI（必要时加一个 CCHE 失效），不做缓存清理 |
| 1622 | Fast Path B（同一个域的 CCU → CCU）：只发 `CP_WAIT_FOR_IDLE`，不清不失效 |
| 1658–1662 | 脏域判定：`has_dirty_ccu_* = !fast_sync \|\| 跟踪器`。只有开着 FastSync 时才信跟踪器 |
| 1733–1741 | `want_uche_clean`：同上 |
| 1798–1800 | `a740_clean_only`：非 A750（即 A740）上满足条件时走"只清不失效" |
| 1841–1856 | v455：清和失效之间用 `CP_WAIT_MEM_WRITES` + `CP_WAIT_FOR_IDLE` 隔开，免得"失效把还没回写的 16×4 脏缓存行丢掉"。默认只对 A750 生效；`NATIVE_METAL_SPLIT_ALL_BARRIERS=1` 可以强制全开，实测无效（13/16） |

这份 `ib_writer.cpp` 和上游 [UniXNU/NativeMetal](https://github.com/UniXNU/NativeMetal) 主分支（`6001811`，2026-12-24）是同一个文件，所以上游同样有这段逻辑。

还没有单独测过的子开关：`NATIVE_METAL_DISABLE_FAST_CLEAR_SYNC`、`_DISABLE_HAZARD_SP_FAST_SYNC`、`_DISABLE_A740_CACHE_CLEAN_ONLY`、`_DISABLE_INDIRECT_CLEAN_ONLY`、`_DISABLE_FAST_SYSMEM_END`、`_DISABLE_FAST_SUBMIT_END`、`_DISABLE_SCOPED_FENCE_SYNC`、`_DISABLE_SYNC_RES_NO_INV`、`_DISABLE_UBWC_UCHE_COHERENT`、`_DISABLE_SHADER_UCHE_FAST_SYNC`、`_DISABLE_FAST_STATIC_INIT`、`_DISABLE_SYSMEM_FAST_CHAIN`。总开关的代价已经可以忽略，就没有继续往下拆。

## 6. 解法

### 永久（推荐）：登录时自动设环境变量

放进图形登录会话（`gui/<uid>`）的环境变量，会被之后从程序坞、访达、`open` 启动的应用继承。用一个"加载时执行一次 `launchctl setenv`"的启动项来做，文件在 [tools/flicker/local.nativemetal.no-fast-sync.plist](../tools/flicker/local.nativemetal.no-fast-sync.plist)。在平板上执行：

```bash
cp local.nativemetal.no-fast-sync.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.nativemetal.no-fast-sync.plist
```

核对：

```bash
launchctl print gui/$(id -u) | grep NATIVE_METAL_DISABLE_FAST_SYNC      # 应该有一行 "NATIVE_METAL_DISABLE_FAST_SYNC => 1"
# 退出并重开应用之后，看显卡进程的环境里有没有（Chrome 的显卡进程名带 "Helper (GPU)"，Electron 的带 "--type=gpu-process"）
ps -axo pid,command | grep -i "helper (gpu)\|gpu-process" | grep -v grep
ps -wwE -o command= -p <显卡进程 pid> | tr ' ' '\n' | grep NATIVE_METAL_DISABLE_FAST_SYNC
```

- 生效范围：加载之后启动的应用。已经开着的要退出重开。WindowServer 不受影响。
- 回退：`launchctl bootout gui/$(id -u)/local.nativemetal.no-fast-sync`，再删掉 plist。环境变量登出即清；想立刻清，在平板上执行 `launchctl unsetenv NATIVE_METAL_DISABLE_FAST_SYNC`。
- **换了驱动版本（NativeMetal 升级，或者换底座）之后先停用它**，再判断花屏还在不在。否则驱动里的修复会被它掩盖。

### 临时（只对一个应用）

```bash
open -na "Google Chrome" --env NATIVE_METAL_DISABLE_FAST_SYNC=1
```

### 行不通，或者代价大的做法

- 在远程登录（SSH）会话里 `launchctl setenv`：只进 `user/<uid>` 域，程序坞启动的应用继承不到。`launchctl bsexec <pid> launchctl setenv …` 报 `141: Reentrancy avoided`。
- Chrome 的 `--disable-gpu-rasterization`、`--disable-lcd-text`：实测无效。
- 在 Chrome 设置里关"硬件加速"：有效，但滚动和视频切换变卡，不划算。

## 7. 代价

压力页两种：**合成压力**是 1500 个不停做变换动画的方块，显卡吃满；**画布压力**是每帧 600 次 `drawImage`，顶到帧率上限 120。对照、关 FastSync 交替各两遍，每次 8 秒。原始数据：[bench.jsonl](evidence/chromium-flicker/bench.jsonl)。

| 遍 | 合成压力 帧/秒（对照 → 关 FastSync） | 每次提交耗时 微秒（对照 → 关） | 画布压力 帧/秒（对照 → 关） | 每次提交耗时 微秒（对照 → 关） |
|---|---|---|---|---|
| 1 | 21.0、20.9 → 19.0、20.2 | 58.3、61.1 → 50.1、47.5 | 120.1 → 120.0 | 22.5、25.1 → 27.9、28.3 |
| 2 | 18.6、19.4 → 19.8、19.3 | 46.3、49.5 → 51.5、57.2 | 120.1 → 119.8 | 28.9、28.4 → 29.6、**68.1** |

- 帧率：两种压力下都没有差别。合成压力的波动范围两边重叠，画布压力都顶在 120。
- 每次提交耗时：合成压力下两边重叠（46–61 微秒）；画布压力下关 FastSync 略高（28–30 对 22–29 微秒）。另有一次 68.1 微秒的离群值，那一次显卡档位掉到了最低档、提交次数也少了，像是被降了频，原因没有查。
- 显卡占用：32–53% 对 31–50%，重叠。
- 结论：日常使用感觉不到差别。它不是严格零开销，画布类负载的提交耗时高几个微秒。

## 8. 做对照时的两条硬规矩

- **屏幕一锁，对照组也不花了。** 原因没有查。第三、四批就是这样作废的：09:16 锁屏，之后跑出来的"10 个子开关个个 0/12"全是假的结果。每组开跑和收尾都要核对，`ioreg -n Root -d1 | grep '"CGSSessionScreenIsLocked"=Yes'` 有输出就是锁着。
- **对照组和候选交替跑。** 花屏命中率本身波动很大（16 轮里 4 到 16 轮），只看一组数字说明不了问题。

## 9. 相关的上游记录

- [UniXNU/NativeMetal#90](https://github.com/UniXNU/NativeMetal/issues/90)：同类现象（Chromium 视频花屏，另有 B 站时显卡 Helper 卡在内核 U 态），2026-12-20 提，至今无人回复。本文只解决花屏，没有涉及 Helper 卡 U 态。
- [zus12873/unixnu-huanmeng#2](https://github.com/zus12873/unixnu-huanmeng/issues/2)：同一作者在幻梦仓库提的汇总。
- [zus12873/unixnu-huanmeng#4](https://github.com/zus12873/unixnu-huanmeng/issues/4)：2026-12-24 向幻梦仓库提交的议题，内容是本文的精简版（现象、复现方法、对照数据、源码线索、绕过、性能代价）。正文留档在 [evidence/chromium-flicker/upstream-issue.md](evidence/chromium-flicker/upstream-issue.md)。

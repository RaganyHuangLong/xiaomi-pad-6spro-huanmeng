# 留档：提交给幻梦仓库的议题（2026-12-24）

- 地址：<https://github.com/zus12873/unixnu-huanmeng/issues/4>（#4，2026-12-24 11:15 提交，用的是 GitHub 账号本人）
- 标题：[Graphics] Chromium/Electron 花屏：来自 NativeMetal 的 FastSync，NATIVE_METAL_DISABLE_FAST_SYNC=1 可消（附复现方法与对照数据）
- 说明：正文里没有地址、用户名和私有仓库链接；以后要改就改线上那份，再同步回这里。

---

## 现象

Chrome 和 Electron 应用（我这里是 ZCode）里随机出现白色/黑色小方块，和 #2、UniXNU/NativeMetal#90 里报的 Chromium 花屏是同一类现象。本议题只说花屏，不涉及那两边提到的显卡 Helper 卡在内核 U 态。

## 结论

- 花屏来自 NativeMetal 的 **FastSync** 路径。
- 给应用设环境变量 **`NATIVE_METAL_DISABLE_FAST_SYNC=1`** 就不再出现，实测性能代价可以忽略。
- 具体是哪一条代码路径丢的数据，没有定位到；下面给出对照数据和源码线索。

## 环境

- 小米平板 6S Pro（sheng，SM8550 / Adreno 740，16 GB），macOS 27.3，原生 16 KB 页
- 幻梦分支 20261223 版（自行构建；构建清单：UniXNU `cc2d2cff`、UniXNU-sheng `d076e96b`、NativeMetal `40ca63f`）
- Chrome 159.0.8154.113
- 显卡、显示相关的启动参数：`gpu-acd=1 gpu-ifpc=1 dpu-scanout=2 dpu-ubwc=2 dpu-vblank=1 vsync=120 vsync-fixed=1 fb-half=2 gpu-power=9 gpu-metal=1 fb-gpu=1 fb-bgra=1 gpu-dcvs=1 gpu-addon=1 ca-triple-buffer=1`

## 坏块的特征

- 只出现在刚合成出来的那个合成层里（例：抖音网页版消息面板的"会话列表"滚动层），同一页面的其他部分正常。
- 实心小矩形，白色为主，也有纯暗的。宽 8、高 4 或 8 个截图像素，按 **16×4** 的格子对齐，约占该层 16×4 格子的 10%。
- 位置每次不同（两次花屏的位置重合约 10%）；静止不动（连拍 3 张一个像素不变）；内容一重画就恢复。
- 单独截这个窗口（`screencapture -l <窗口号>`）和截整屏一样，所以坏块在 Chrome 显卡进程画出来的内容里，不是系统合成或屏幕直出的问题。
- 驱动计数器（`sysctl kern.unixnu_disp_diag`）全程零报错。

## 复现方法

1. 用独立配置目录起一个带调试口的 Chrome：`--user-data-dir=/tmp/hm-chrome-test --remote-debugging-port=9333`，打开抖音网页版并登录。不登录没有消息面板，复现不了。
2. 通过 CDP 反复"关闭消息面板 → 打开消息面板"，每轮等 2.5 秒，用 `Page.captureScreenshot` 抓一张页面画面。
3. 数"会话列表"区域里宽 8、高 4 或 8 的纯白实心块，超过 30 个算这一轮花了。
4. 一组 16 轮。对照组花 4–16 轮。

## 对照数据

每组：带一个变量重启测试 Chrome → 关开面板 16 轮 → 数花了的轮数。环境变量用 `open --env` 传入，并核实进了显卡进程。

第一批：

| 配置 | 花屏轮数 |
|---|---|
| 对照 | 11/16（另两次 11/16、10/16） |
| Chrome `--disable-gpu-rasterization` | 11/16 |
| `NATIVE_METAL_DISABLE_UBWC=1` | 8/16 |
| **`NATIVE_METAL_DISABLE_FAST_SYNC=1`** | **0/16** |
| Chrome `--disable-lcd-text` | 8/16 |
| `NATIVE_METAL_FORCE_SYSMEM=1` | 12/16 |
| `NATIVE_METAL_PREFER_SYSMEM_1X=1` | 14/16 |

第五批（对照组与候选交替，每组开跑和收尾都核对了屏幕没锁）：

| 配置 | 花屏轮数 |
|---|---|
| 对照 | 16/16 |
| `NATIVE_METAL_SPLIT_ALL_BARRIERS=1` | 13/16 |
| 对照 | 10/16 |
| **`NATIVE_METAL_DISABLE_FAST_SYNC=1`** | **0/16** |
| 对照 | 10/16 |
| `NATIVE_METAL_DISABLE_SCOPED_EVENT_SIGNAL=1` | 10/16 |
| 对照 | 4/16 |
| `NATIVE_METAL_DISABLE_FAST_CCU_BARRIER=1` | 10/16 |

关 FastSync 总开关三次都是 0/16（合计 0/48），其余开关都没有让花屏消失。

做这类对照时踩过的两个坑：

- **屏幕一锁，对照组也不花了**，结果全是假的 0。每组前后都要核对：`ioreg -n Root -d1 | grep '"CGSSessionScreenIsLocked"=Yes'` 有输出就是锁着。
- 命中率本身波动很大（4/16 到 16/16），对照组和候选必须交替跑。

## 源码线索

位置在 NativeMetal `40ca63f` 的 `cpp/pm4-a740/src/ib_writer.cpp`。这个文件和上游 UniXNU/NativeMetal 主分支 `6001811`（2026-12-24）是同一个文件。

- 15–21：`fast_sync_disabled()` 读 `NATIVE_METAL_DISABLE_FAST_SYNC`。
- 1021–1024：`emit_a740_uche_coherent_barrier()` 在开关打开时退回完整的 `emit_a740_barrier(true, true, true)`。
- 1446–1449：`emit_a740_barrier_ex()` 里 `fast_sync = !fast_sync_disabled()`，下面的快速路径都以它为前提。
- 1504：Fast Path A；1559：`cs_to_cs_buf`；1622：Fast Path B（同一个域的 CCU → CCU 只发 `CP_WAIT_FOR_IDLE`）。
- 1658–1662：`has_dirty_ccu_* = !fast_sync || 跟踪器`；1733–1741：`want_uche_clean` 同样只在 FastSync 下依赖 `dirty_domains_`。
- 1798–1800：`a740_clean_only`（非 A750 走"只清不失效"）。
- 1841–1856：v455 把"清"和"失效"隔开的保护默认只对 A750 生效；`NATIVE_METAL_SPLIT_ALL_BARRIERS=1` 可以强制全开，实测无效。

**推断，未证实**：FastSync 下屏障要不要清缓存依赖 `dirty_domains_`。某次颜色输出写入没有被记进去，后面采样这块内容之前没有清 CCU 缓存（注释里写的 "16x4 cache lines"），采到了旧数据。坏块按 16×4 对齐、静止、位置随机、重画即好，和这个推断对得上，但没有找到具体的漏记路径。

## 绕过

放进图形登录会话（`gui/<uid>`）的环境变量，会被之后从程序坞、访达、`open` 启动的应用继承。用一个"加载时执行一次 `launchctl setenv`"的启动项即可：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>local.nativemetal.no-fast-sync</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/launchctl</string>
        <string>setenv</string>
        <string>NATIVE_METAL_DISABLE_FAST_SYNC</string>
        <string>1</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
</dict>
</plist>
```

存成 `~/Library/LaunchAgents/local.nativemetal.no-fast-sync.plist`，执行 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.nativemetal.no-fast-sync.plist`，之后启动的 Chrome、Electron 应用都不再花屏。

两个注意点：

- 在 SSH 会话里 `launchctl setenv` 只进 `user/<uid>` 域，程序坞启动的应用继承不到。只给单个应用临时传可以用 `open --env KEY=VALUE`。
- 换了驱动版本之后先停用它，再判断花屏还在不在。

## 性能代价

两种压力页：1500 个不停做变换动画的方块（合成压力），每帧 600 次 `drawImage`（画布压力）。对照、关 FastSync 交替各两遍，每次 8 秒。

| 项 | 对照 | 关 FastSync |
|---|---|---|
| 合成压力 帧/秒 | 18.6–21.0 | 19.0–20.2 |
| 画布压力 帧/秒 | 120（上限） | 120（上限） |
| 每次提交耗时，合成压力 | 46–61 微秒 | 48–57 微秒 |
| 每次提交耗时，画布压力 | 22–29 微秒 | 28–30 微秒（另有一次 68 微秒的离群值） |
| 显卡占用 | 32–53% | 31–50% |

日常使用感觉不到差别。

## 其他

- 还没有单独测过的子开关：`NATIVE_METAL_DISABLE_FAST_CLEAR_SYNC`、`_DISABLE_HAZARD_SP_FAST_SYNC`、`_DISABLE_A740_CACHE_CLEAN_ONLY`、`_DISABLE_INDIRECT_CLEAN_ONLY`、`_DISABLE_FAST_SYSMEM_END`、`_DISABLE_FAST_SUBMIT_END`、`_DISABLE_SCOPED_FENCE_SYNC`、`_DISABLE_SYNC_RES_NO_INV`、`_DISABLE_UBWC_UCHE_COHERENT`、`_DISABLE_SHADER_UCHE_FAST_SYNC`、`_DISABLE_FAST_STATIC_INIT`、`_DISABLE_SYSMEM_FAST_CHAIN`。总开关的代价已经可以忽略，就没有继续往下拆。
- 需要的话可以配合进一步验证：提供逐轮记录、在指定的调试开关下重跑等。

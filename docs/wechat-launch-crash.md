# 微信一启动就崩：取决于用哪条路径启动

2026-12-24，小米平板 6S Pro（16GB）上的 macOS 27.3（26C5035r），幻梦分支 `huanmeng/20261223` 的 `hm23d`。微信 4.2.1，App Store 版（270627）和官网版（270692）都有。

## 0. 结论

- **崩不崩取决于微信是用哪条路径启动的。** 同一个二进制、同一个文件，环境变量、工作目录、进程标志完全一样，只有启动路径不同：

  | 启动路径 | 结果 |
  |---|---|
  | `/Applications/WeChat.app/Contents/MacOS/WeChat` | 正常。4 次启动全部正常，包括后来从访达启动、一直在用的那次 |
  | `/System/Volumes/Data/Applications/WeChat.app/Contents/MacOS/WeChat` | 必崩。3 次，启动后 11–21 秒 |

- **平板和原生 Mac 只差一处。** 启动服务（LaunchServices）在平板上把 `/Applications` 下的应用登记成上面第二条那个物理路径，在原生 Mac 上登记成 `/Applications/…`。所以"按名字或标识找应用"的启动方式（`open -a`、`open -b`）在平板上拿到的都是会崩的那条路径。我写了一个只读的对照程序，把十个路径接口在两台机器上各问了一遍，除了启动服务这一处，其余逐行相同（第 3 节）。
- **别的应用不受影响。** 平板上所有应用都是这样登记的，ZCode 的进程路径就是物理路径，运行正常。是微信的加载器对这个写法敏感。
- **现在的用法**：在访达里双击 `/Applications/WeChat.app`，或者把它从访达拖进程序坞、用图标启动。不要用 `open -a WeChat`、`open -b com.tencent.xinWeChat`。
- **没有彻底解决。** 要改的是平台这一层，见第 6 节。

## 1. 现象

- 微信 4.2.1 启动后几秒到二十几秒崩溃，SIGSEGV，`pc = 0`。
- 官网版（270692）每次都崩，启动后约 3.3 秒。App Store 版（270627）时而崩时而不崩，崩的时候在启动后 11–21 秒。
- 崩溃之后进程还会挂约 2.2 秒。那是崩溃报告器在生成报告，不是故障的一部分。

## 2. 哪些启动方式会崩

| 启动方式 | 结果 | 依据 |
|---|---|---|
| `open -a WeChat` | 崩 | 平板上测过 |
| `open -b com.tencent.xinWeChat` | 崩 | 平板上测过 |
| 访达里双击 | 正常 | 平板上测过。23:32 启动的那个进程，23:50 核对时还在运行，进程路径是 `/Applications/WeChat.app/…` |
| 程序坞图标 | 正常 | 平板上排查时的结论 |
| Spotlight、"登录时打开"、`weixin://` 链接 | 推断会崩 | 没测。这几种都是经启动服务找应用，按同一机制推断 |
| `open /Applications/WeChat.app`（按路径交给 `open`） | 不知道 | 没测 |

## 3. 原因

### 3.1 平台这一层：启动服务登记的是物理路径

启动服务的数据库可以用它自带的工具整份倒出来看：

```
LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
"$LSREG" -dump | grep -c '^path:  */Applications/'
"$LSREG" -dump | grep -c '^path:  */System/Volumes/Data/Applications/'
```

| 机器 | 记成 `/Applications/…` | 记成 `/System/Volumes/Data/Applications/…` |
|---|---|---|
| 原生 MacBook Pro，macOS 15.7 | 199 条 | 0 条 |
| 这台平板，macOS 27.3 + 幻梦 `hm23d` | 0 条 | 41 条 |

平板上 `/Applications` 里有 7 个应用（不算 Safari 的替身），逐个问启动服务，全部是物理路径：ErhaiStatus、Google Chrome、ShengThermal、WeChat、wpsoffice、Xiaomi Fingerprint、ZCode。逐个的输出在证据目录的 `lsregister-apps-sheng.txt`。

正在运行的进程也能看出来。ZCode 的进程路径是 `/System/Volumes/Data/Applications/ZCode.app/…`，微信从访达启动后是 `/Applications/WeChat.app/…`，见 `running-paths-sheng.txt`。

所以：经启动服务找应用的启动方式，在平板上拿到的都是 `/System/Volumes/Data/Applications/…`，微信用这条路径启动就崩。

### 3.2 对照：十个路径接口，两台机器逐行相同

排查时一度以为差异在内核和基础库（`realpath()` 和内核的 `F_GETPATH` 对同一条路径给出不同写法）。我把同一份对照程序 [tools/pathcheck](../tools/pathcheck/) 在原生 MacBook Pro（macOS 15.7）和平板上各跑了一遍，结论是这一层没有差异：

| 接口 | 写法 1：`/Applications/…/Info.plist` | 写法 2：`/System/Volumes/Data/Applications/…/Info.plist` |
|---|---|---|
| `realpath()` | 原样 | 原样（物理路径） |
| `stringByStandardizingPath` | 原样 | 原样（物理路径） |
| `fcntl(F_GETPATH)`、`getattrlist(ATTR_CMN_FULLPATH)`、`FSRefMakePath`、`CFURLCreateFileReferenceURL`、`stringByResolvingSymlinksInPath`、`NSURL URLByResolvingSymlinksInPath`、进程内的 `MDItemCopyAttribute(kMDItemPath)`（这一项问的是应用包） | 都是 `/Applications/…` | 都是 `/Applications/…` |
| `statfs()` | 数据卷的挂载信息 | 相同 |
| **启动服务：这个标识的应用在哪** | `/Applications/WeChat.app` | 平板上：物理路径 |

- 表里每一行在两台机器上结果相同，只有最后一行不同。完整输出在 `pathcheck-native-macos-15.7.txt` 和 `pathcheck-sheng-macos-27.3.txt`。
- **更正一处**：排查时记成"Spotlight 索引也把应用记成物理路径"，依据是 `mdls -name kMDItemPath` 给出物理路径。原生 Mac 上这条命令同样给物理路径；进程内的接口则两边都给 `/Applications/…`。Spotlight 不是差异。
- 两处没深究的差别：`statfs()` 报的标志位，原生是 `0x4909080`，平板是 `0x4809000`。
- **局限**：原生对照机是 macOS 15.7，平板是 27.3。系统版本带来的差别没有排除，原生 27.x 的启动服务怎么登记，我手上没有机器可查。

### 3.3 微信这一层：加载器对路径写法敏感

这一层是平板上排查时的分析。我没有复核：要复核就得让微信按会崩的路径再启动，那要先退出正在用的微信。

- 微信的加载器 `libwxld.dylib`（内部名 `wcdy_wrapper`）启动时逐级解析路径，一次启动约 40 万次 `getattrlist` / `lstat` / `statfs`。
- `Contents/Frameworks/` 下的库是跳板壳：每个导出函数是 `adrp x9` / `ldr x9, [x9, #off]` / `br x9` 三条指令。指针表在 `__DATA,__bss`，全零初始化，没有任何重定位指向它，只能由加载器在运行时回填。
- 路径写法对不上时，加载器把真库加载进来了，却没有回填这张表。主线程随后调用跳板壳里的函数，跳到 0。
- 崩溃的栈：主线程，dyld `start` → `libwxld.dylib` 的 `LdMain+200` → `libwxld + 128760` → `wechat.dylib` → 跳板壳 → `pc = 0`。
- 官网版死在 `wechat.dylib + 0x53AB6BC`（调 `mmcronet` 的 `quic_set_logger_level`），App Store 版死在 `wechat.dylib + 84694324`。偏移只对各次的构建有效。
- 加载器自己的日志在微信容器里的 `Documents/app_data/log/LD_*.xlog`，是加密的 Mars xlog，解不开。

## 4. 现在怎么用

1. 在访达里双击 `/Applications/WeChat.app`。或者把它从访达拖进程序坞，用图标启动。
2. 不用 `open -a WeChat`、`open -b com.tencent.xinWeChat`。
3. Spotlight、"登录时打开"、`weixin://` 链接，用之前先试一次。

## 5. 换一台机器怎么查

编译对照程序（只读，不写文件，不改启动服务的数据库）：

```
clang -fobjc-arc -fblocks -Wno-deprecated-declarations -framework Foundation -framework CoreServices \
    tools/pathcheck/pathcheck.m -o /tmp/pathcheck
/tmp/pathcheck /Applications/WeChat.app
```

最后一行是启动服务登记的路径。给出 `/System/Volumes/Data/Applications/…`，就是本文的情况。

要看某个应用实际是用哪条路径启动的：

```
ps -axo pid,comm | grep 'WeChat.app/Contents/MacOS/WeChat'
```

## 6. 要彻底解决

- 要改的是平台：让启动服务对 `/Applications` 下的应用按 `/Applications/…` 登记。
- 试过、无效：`lsregister -f /Applications/WeChat.app`；`lsregister -u` 之后再 `-f`。登记结果都回到物理路径。
- 上游有两个合并请求和"系统卷、数据卷怎么呈现"有关。我没试过，不知道和这次有没有关系：
  - [UniXNU/UniXNU #400](https://github.com/UniXNU/UniXNU/pull/400)：`owner-vg-vfs=1`（默认关），把系统卷和数据卷这两个独立的 APFS 容器向 `getattrlist` / `statfs` 的调用方表现为一个卷组。写这篇时未合并，正文写明没上过机。
  - [UniXNU/UniXNU #391](https://github.com/UniXNU/UniXNU/pull/391)：把 owner Data 卷设为不在访达里显示、防止被卸载。写这篇时未合并。
- 没有改过微信包里的任何文件。

## 7. 排查里用得上的几条

- **lldb 挂不上微信**：`task_for_pid` 返回 err 5，内核直接拒绝调试这个加固进程。
- **应用是按哪条路径启动的，要尽早看。** `open -a`、`open -b` 在移植系统上给的路径，可能和从访达启动的不是同一种写法。`ps` 的 `comm` 列就是进程的可执行路径。
- 查日志用 `/usr/bin/log`，`--start` 不要带小数秒。
- `fs_usage` 在调用**返回时**才记一行，显示的路径可能已经被改写，不可靠。真实的文件名看 `PgIn` / `PAGE_IN_FILE` 行。
- `spindump` 的文本报告里，`*` 开头的帧是内核帧。连续采样：`spindump <进程名> <秒数> <频率> -onlyTarget -timeline -noBinary -noProcessingWhileSampling`，要 root。
- **冷启动慢是另一回事。** 冷启动时 dyld 的库验证（`F_CHECK_LV`）被 `AppleSystemPolicy.kext` 接管后同步去问 `syspolicyd`，每轮 0.13–0.6 秒，`wechat.dylib` 那次 2.9 秒；普通加固进程里同一项检查是 25 毫秒。它只让冷启动更慢，和崩溃没有必然关系。
- 崩溃报告在 `~/Library/Logs/DiagnosticReports/WeChat-*.ips`。

## 8. 没做、没验证的

- 官网版（270692）按 `/Applications/…` 路径启动。它之前的每一次启动都是经启动服务的，所以"官网版有问题"的判断可能是错的。它现在还在废纸篓里，没有删。
- Spotlight、"登录时打开"、`weixin://` 链接、`open /Applications/WeChat.app`。
- 原生 27.x 的启动服务怎么登记。
- 原生 Mac 上微信按物理路径启动崩不崩。
- `owner-vg-vfs=1` 下的表现。
- 启动服务为什么在平板上登记成物理路径，没有查到。

## 9. 排查中推翻过的假设

| 当时的假设 | 为什么不成立 |
|---|---|
| App Store 版正常，官网版有问题 | App Store 版按物理路径启动一样崩。第一次"正常"只是因为那次是按路径启动的 |
| 后台加载线程卡在 `dlopen` | 那个线程只是碰巧在场。第五次启动时所有线程都空闲，照样崩 |
| 崩溃前主线程卡了 2.2 秒 | 那是崩溃报告阶段 |
| Gatekeeper 慢是根因 | 只在冷启动时出现，加重启动耗时，但不是必要条件 |
| 容器里有不匹配的残留、安装包被改、多出文件、`/usr/lib` 异常、隔离属性、`hw.unixnu_dpu_ubwc_scanout`、信任评估、第三方安全组件、冷读盘 | 逐项排除 |
| `realpath()` 和 `F_GETPATH` 不一致是移植平台的问题 | 原生 Mac 上结果相同（第 3.2 节） |

## 附：证据文件

都在 [docs/evidence/wechat-launch-crash/](evidence/wechat-launch-crash/)，说明见其中的 README。

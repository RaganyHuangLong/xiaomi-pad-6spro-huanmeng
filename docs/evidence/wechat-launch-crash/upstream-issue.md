## 现象

微信 4.2.1 在这台平板上启动后几秒到二十几秒崩溃，SIGSEGV，`pc = 0`。

- App Store 版（270627）：从访达双击启动正常，用 `open -a WeChat`、`open -b com.tencent.xinWeChat` 启动必崩。
- 官网版（270692）：每次都崩。它每次都是经启动服务启动的，按路径启动没有单独测过。

## 结论

- **崩不崩只取决于微信是用哪条路径启动的。** 同一个二进制、同一个文件，环境变量、工作目录、进程标志完全一样：

  | 启动路径 | 结果 |
  |---|---|
  | `/Applications/WeChat.app/Contents/MacOS/WeChat` | 正常，4 次 |
  | `/System/Volumes/Data/Applications/WeChat.app/Contents/MacOS/WeChat` | 必崩，3 次，启动后 11–21 秒 |

- **平台上有一处和原生 Mac 不同：启动服务把 `/Applications` 下的应用登记成 `/System/Volumes/Data/Applications/…`。** 所以凡是经启动服务找应用的启动方式，拿到的都是这个物理路径。
- 其余应用不受影响。ZCode 的进程路径就是物理路径，运行正常。是微信的加载器对路径写法敏感。

## 对照数据

启动服务数据库里，`/Applications` 下应用两种登记写法的条数：

| 机器 | `/Applications/…` | `/System/Volumes/Data/Applications/…` |
|---|---|---|
| 原生 MacBook Pro，macOS 15.7 | 199 | 0 |
| 本平板，macOS 27.3 + 幻梦 20261223 | 0 | 41 |

平板上 `/Applications` 里 7 个应用逐个查，全部登记成物理路径。

我另外写了一个只读的对照程序，对同一个文件的两种写法各问了十个接口：`realpath()`、`fcntl(F_GETPATH)`、`getattrlist(ATTR_CMN_FULLPATH)`、`statfs()`、`FSRefMakePath`、`CFURLCreateFileReferenceURL`、`stringByResolvingSymlinksInPath`、`stringByStandardizingPath`、`NSURL URLByResolvingSymlinksInPath`、进程内的 `MDItemCopyAttribute(kMDItemPath)`。

- **这十行在原生 Mac 和平板上逐行相同。** `realpath()` 和 `stringByStandardizingPath` 对物理写法原样返回，其余都给 `/Applications/…`。
- 只有最后一步"问启动服务：这个标识的应用在哪"不同：原生 `/Applications/WeChat.app`，平板 `/System/Volumes/Data/Applications/WeChat.app`。
- 局限：原生对照机是 macOS 15.7，平板是 27.3，系统版本带来的差别没有排除。

## 微信这一层（崩溃分析，供参考）

- 崩溃的栈：主线程，dyld `start` → `libwxld.dylib` 的 `LdMain+200` → `libwxld + 128760` → `wechat.dylib` → `Contents/Frameworks/` 下的跳板壳 → `pc = 0`。
- 跳板壳每个导出函数是 `adrp` / `ldr` / `br` 三条指令，指针表在 `__DATA,__bss`，全零初始化，没有任何重定位指向它，只能由加载器在运行时回填。用物理路径启动时，加载器没有回填这张表。
- `libwxld.dylib` 启动时逐级解析路径，一次约 40 万次 `getattrlist` / `lstat` / `statfs`。具体是哪一步对不上，没有定位到。

## 试过的

- `lsregister -f /Applications/WeChat.app`，以及 `lsregister -u` 之后再 `-f`：登记结果都回到物理路径。
- 没有改过微信包里的文件。

## 现在的绕法

从访达双击 `/Applications/WeChat.app`，或者把它拖进程序坞、用图标启动。Spotlight、"登录时打开"、`weixin://` 链接按同一机制推断会崩，没有逐个测。

## 想请你们看的

1. 启动服务在这套系统上为什么把 `/Applications` 下的应用登记成物理路径，有没有办法让它按 `/Applications/…` 登记。
2. 这和上游 UniXNU/UniXNU#400（`owner-vg-vfs=1`，把两个独立的 APFS 容器向 `getattrlist` / `statfs` 的调用方表现为一个卷组）有没有关系。那个开关我没有试过。

## 环境

- 小米平板 6S Pro（sheng，SM8550），16 GB，macOS 27.3（26C5035r）
- 幻梦分支 20261223 版，自行构建（UniXNU `cc2d2cff`、UniXNU-sheng `d076e96b`、NativeMetal `40ca63f`），和 #4 是同一套
- 微信 4.2.1（270627、270692）

## 完整记录

都在 https://github.com/RaganyHuangLong/xiaomi-pad-6spro-huanmeng ：

- `docs/wechat-launch-crash.md`：定位过程、对照数据、没验证的项
- `tools/pathcheck/`：对照程序源码
- `docs/evidence/wechat-launch-crash/`：两台机器上的完整输出、平板上各应用的登记路径

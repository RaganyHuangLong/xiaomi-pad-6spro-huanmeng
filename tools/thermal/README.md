# ShengThermal：菜单栏温度显示（小米平板 6S Pro）

一个 206 行的 Objective-C 小程序，在菜单栏显示这台平板上最热的 CPU 簇温度，下拉看全部分区和电池温度。

**只读。** 它读内核给出的诊断信息并显示出来，不做任何控制（这台平板没有风扇，也没有可以调的温控开关）。

## 显示什么

- **菜单栏标题**：最热的 CPU 簇温度，°C。低于 70 绿色，70 到 85 橙色，85 及以上红色。鼠标停上去的提示是 "SM8550 温度（最热 CPU 簇）"。
- **下拉菜单**：8 个分区各自的"当前温度 / 降频点"，外加电池温度。每 2 秒刷新一次。
- **分区**：CPU 小核 ×3（`cpu0-2`）、CPU 大核 ×4（`cpu3-6`）、CPU 超大核（`cpu7`）、CPU 系统（`cpuss`）、GPU、基带（`modem`）、其他（`other`）、未命名（`unnamed`）。

一次实际输出（`-once` 测试模式，12-24 23:50，平板待机时）：

```
cpu0-2     45.5 /  92.3
cpu3-6     46.1 /  97.1
cpu7       44.6 /  97.9
cpuss      45.3 /  92.3
gpu        42.0 /  88.8
modem      42.8 /  80.9
other      44.0 /  88.4
unnamed    43.2 /  82.9
battery   32.1
hottest   46.1
```

## 数据从哪来

两个 sysctl，都只有文本形式：

- `kern.unixnu_disp_diag` 里的 `[thermal]` 行，形如 `cpu0-2 48.7/92.3 cpu3-6 62.1/97.1 …`。斜杠前是当前温度，后是降频点。
- `kern.unixnu_charger_diag` 里 `battery:` 那一段的 `temp=`，单位 0.01 °C。

**这两个 sysctl 的文本格式是移植内核定的。格式变了，就要改 `ParseZone` 和 `ParseBatteryTemp`**，改完用 `-once` 核对。读不到的分区显示 `--`。

## 文件

| 文件 | 说明 |
|---|---|
| `main.m` | 全部源码，和平板上正在用的那份逐字节相同 |
| `Info.plist` | 应用包的属性列表。平板上是二进制格式，这里转成了文本格式，内容不变 |
| `local.sheng-thermal.plist` | 启动项：登录进桌面后自动运行，退出了会被重新拉起 |

源码第一行的 SPDX 许可标识照原样保留。

## 构建和自测

```
clang -fobjc-arc -framework AppKit main.m -o ShengThermal
./ShengThermal -once
```

`-once` 解析一次、打印、退出，返回 0 表示读到了 CPU 温度。它在任何界面初始化之前就处理完，可以放进脚本里当"读一次温度"的命令用，一次约 0.02 秒。

## 装成应用并开机自启

平板上现在装的样子：

```
/Applications/ShengThermal.app/Contents/Info.plist
/Applications/ShengThermal.app/Contents/MacOS/ShengThermal
~/Library/LaunchAgents/local.sheng-thermal.plist
```

照这个样子装，用的是 launchd 的标准做法：

```
mkdir -p /Applications/ShengThermal.app/Contents/MacOS
cp Info.plist /Applications/ShengThermal.app/Contents/
cp ShengThermal /Applications/ShengThermal.app/Contents/MacOS/
codesign --force --deep -s - /Applications/ShengThermal.app
cp local.sheng-thermal.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.sheng-thermal.plist
```

**这六条我没有从头重装验证过。** 平板上当初装的时候没有留下命令记录，上面是按装好的结果反推的：程序和属性列表的位置、启动项文件的内容，以及包上带着一份本地签名（`codesign -dv` 显示 `Signature=adhoc`）。

验证过的是装好之后的状态（12-24 23:52）：启动项已加载，状态 running，拉起过 1 次、没有退出过；进程在运行；`-once` 出数。

## 卸载

```
launchctl bootout gui/$(id -u)/local.sheng-thermal
rm ~/Library/LaunchAgents/local.sheng-thermal.plist
rm -r /Applications/ShengThermal.app
rm /tmp/sheng-thermal.stdout.log /tmp/sheng-thermal.stderr.log
```

同样没有实测过。

## 开销

12-24 23:52 在平板上量，`top` 采了两次：处理器 1.4% 和 2.3%，内存 20 MB，6 个线程。

标准输出是空的，错误输出里只有一行显卡驱动的提示。两个日志在 `/tmp/sheng-thermal.stdout.log` 和 `/tmp/sheng-thermal.stderr.log`。

## 范围

只在这一台平板、这一个底座（幻梦分支 `hm23d`，macOS 27.3）上用过。同一台平板上的 ErhaiStatus 面板也能看电池温度，菜单里留了一行提示。

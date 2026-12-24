# 证据文件：微信启动崩溃

都是 2026-12-24 的原始输出，没有改过内容。

| 文件 | 是什么 |
|---|---|
| `pathcheck-native-macos-15.7.txt` | [tools/pathcheck](../../tools/pathcheck/) 在原生 MacBook Pro（macOS 15.7）上的完整输出 |
| `pathcheck-sheng-macos-27.3.txt` | 同一个程序在小米平板 6S Pro（macOS 27.3，幻梦分支 `hm23d`）上的完整输出。第一行是编译出来的文件，后面是输出 |
| `lsregister-apps-sheng.txt` | 平板上 `/Applications` 里每个应用，启动服务登记的路径 |
| `running-paths-sheng.txt` | 平板上正在运行、可执行文件在应用目录下的进程，以及各自的可执行路径 |
| `upstream-issue.md` | 提给幻梦仓库的议题正文：[zus12873/unixnu-huanmeng#5](https://github.com/zus12873/unixnu-huanmeng/issues/5) |

对照的结论和读法见 [docs/wechat-launch-crash.md](../../docs/wechat-launch-crash.md) 第 3 节。

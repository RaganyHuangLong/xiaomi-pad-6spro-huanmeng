# pathcheck：同一个文件的两种路径写法，问一圈系统接口

只读。不写文件，不改启动服务的数据库。

## 做什么

拿一个应用包，对它里面的 `Contents/Info.plist` 用两种写法去问十个接口，看各自给出哪种写法：

- 写法 1：`/Applications/<应用>.app/Contents/Info.plist`
- 写法 2：`/System/Volumes/Data/Applications/<应用>.app/Contents/Info.plist`

最后再问启动服务一次：这个标识的应用登记在哪里。

## 用法

```
clang -fobjc-arc -fblocks -Wno-deprecated-declarations -framework Foundation -framework CoreServices \
    pathcheck.m -o /tmp/pathcheck
/tmp/pathcheck /Applications/WeChat.app
```

要装命令行工具（`clang`）。`-fblocks` 不能省，程序里用了 block。

## 怎么读

- 每行一个接口，两列是两种写法进去之后得到的结果，最右一列"相同 / 不同"指两个结果是不是字面上一样。
- 最后一行是启动服务登记的路径。原生 Mac 上是 `/Applications/<应用>.app`；本文遇到的那台平板上是 `/System/Volumes/Data/Applications/<应用>.app`。
- 两台机器上的完整输出在 [docs/evidence/wechat-launch-crash/](../../docs/evidence/wechat-launch-crash/)，说明见 [docs/wechat-launch-crash.md](../../docs/wechat-launch-crash.md) 第 3 节。

## 另外两条命令

数一数启动服务把 `/Applications` 下的应用登记成了哪种写法：

```
LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
"$LSREG" -dump | grep -c '^path:  */Applications/'
"$LSREG" -dump | grep -c '^path:  */System/Volumes/Data/Applications/'
```

看一个应用实际是用哪条路径启动的（`comm` 列就是进程的可执行路径）：

```
ps -axo pid,comm | grep 'WeChat.app/Contents/MacOS/WeChat'
```

## 在哪些系统上跑过

原生 MacBook Pro 的 macOS 15.7，和一台小米平板 6S Pro 上的 macOS 27.3（UniXNU 幻梦分支）。

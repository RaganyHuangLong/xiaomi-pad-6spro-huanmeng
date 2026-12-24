# Chromium/Electron 花屏：复现与对照工具（2026-12-24）

结论、对照数据和原因分析见 [docs/chromium-flicker.md](../../docs/chromium-flicker.md)。

## 这些脚本是干什么的

- 在 Mac 上运行，经远程登录（SSH）操作**平板上的一个测试 Chrome**：独立配置目录 `/tmp/hm-chrome-test`，不碰平板上自己的 Chrome。不走 fastboot，不改系统设置。
- 通过 Chrome 的调试接口（CDP）反复"关闭消息面板 → 打开消息面板"，每轮抓一张页面画面，数画面里的坏块。

## 准备

1. 脚本里写死了 `/tmp/hm-tools`、`/tmp/hm-shots` 两个路径，先把整个目录拷到 `/tmp/hm-tools`。
2. `export PAD_SSH=<平板上的用户名>@<平板地址>`，脚本连平板全靠它。SSH 密钥默认用 `~/.ssh/id_ed25519_pad6spro`，不是这个路径就改脚本里的 `KEY` / `KEYF`。
3. 平板上打开"远程登录"。平板熄屏后会断 Wi-Fi，长跑前在平板上执行 `caffeinate -i -t <秒>` 顶着。
4. Mac 上要有自带 `WebSocket` 的 node（当时用的是 v24.13.0）；`hm_blocks.py`、`hm_speckle.py` 要 Python 的 `numpy` 和 `Pillow`。

## 用法

1. 开隧道，把平板上的调试口接到本机 9333：
   `ssh -i ~/.ssh/id_ed25519_pad6spro -N -L 9333:127.0.0.1:9333 "$PAD_SSH"`
2. 启动测试 Chrome 并打开抖音网页版，然后在平板上这个窗口里登录一次：
   `bash /tmp/hm-tools/hm_launch_any.sh /tmp/hm-chrome-test 9333 'https://www.douyin.com/jingxuan'`
3. 跑一组对照，默认 16 轮：
   `ROUNDS=16 bash /tmp/hm-tools/hm_run_cfg.sh <标签> [KEY=VALUE …] [-- Chrome 开关 …]`
   - 对照组：`bash /tmp/hm-tools/hm_run_cfg.sh 对照`
   - 关 FastSync：`bash /tmp/hm-tools/hm_run_cfg.sh 关FastSync NATIVE_METAL_DISABLE_FAST_SYNC=1`
   - 整批（对照组与候选交替）：`bash /tmp/hm-tools/hm_batch5.sh`
4. 性能压力（对照、关 FastSync 交替各两遍）：`bash /tmp/hm-tools/hm_bench_run.sh`
5. 用完在平板上删掉配置目录（里面有登录状态）：`rm -rf /tmp/hm-chrome-test`

`hm_run_cfg.sh` 开跑时连不上平板、或者屏幕锁着，会直接退出不跑。

## 文件

| 文件 | 干什么 |
|---|---|
| `hm_run_cfg.sh` | 一组对照的全流程：核对屏幕没锁 → 重启测试 Chrome → 关开面板数坏块 → 汇总 → 再核对 |
| `hm_relaunch.sh` | 重启测试 Chrome（保留配置目录和登录），环境变量经 `open --env` 传入 |
| `hm_launch_any.sh` | 用指定的配置目录、调试口、网址启动测试 Chrome（会先删掉该配置目录） |
| `hm_toggle.mjs` | 关开消息面板 N 轮，每轮抓页面画面、数坏块；写 `/tmp/hm-shots/toggle/<标签>.log` |
| `hm_blocks.py` | 数一张截图里的坏块（宽 8、高 4 或 8 像素的纯白实心块） |
| `hm_speckle.py` | 给一批真实屏幕截图打"花屏分"（数孤立、内部均匀的小方块） |
| `hm_step.mjs`、`hm_eval.mjs` | 在页面里执行一段 JS；前者抓图数块，后者只打印结果 |
| `hm_fetch_score.sh`、`hm_screen_loop.sh` | 截平板的真实屏幕并取回 Mac 打分（后者拷到平板上运行） |
| `hm_bench.mjs`、`hm_bench_run.sh` | 性能压力页与测量 |
| `hm_batch5.sh` | 第五批对照的清单 |
| `local.nativemetal.no-fast-sync.plist` | 解法用的启动项，用法见文档第 6 节 |

## 硬规矩

- **屏幕一锁，对照组也不花了，结果全是假的 0。** 每组开跑和收尾都要看到输出里的"屏幕：没锁"。
- 对照组和候选交替跑；每组只改一个变量。
- 按页面元素现找按钮，不按坐标盲点（会点到"展开"按钮，把消息中心变成全屏）。
- 配置目录里有登录状态，用完必须删。
- 实验截图等产物放点开头的目录，或者用完立刻删：放在普通目录里，系统空闲时的图片分析会把它们全部处理一遍，白烧几个小时 CPU。

## 2026-12-24 改动说明

入库时把脚本里写死的平板地址换成了 `PAD_SSH` 变量，并给 `hm_run_cfg.sh` 加了"连不上或锁着就不跑"。这两处改动只用假连接空跑过四种情况（没设变量、连不上、锁屏、没锁），**还没有在平板上整组跑过**；其余脚本与当天实测时用的内容一致。

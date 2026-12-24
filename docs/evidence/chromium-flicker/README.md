# 证据：Chromium/Electron 花屏对照（2026-12-24）

都是当天上午在同一台平板上跑出来的原始记录，没有改过。数字怎么读见 [chromium-flicker.md](../../chromium-flicker.md) 第 4、7 节。

| 文件 | 是什么 |
|---|---|
| `batch1.log` | 第一批汇总行：每组的重启信息加"花屏轮数 X / 16" |
| `A0-control.log`、`t2.log`、`B3-NM_DISABLE_FAST_SYNC.log` | 第一批里两次对照组和"关 FastSync"那组的逐轮记录（每轮的花屏块数，0 为没花） |
| `batch5.log` | 第五批汇总行：每组开跑、收尾时的锁屏核对和显卡省电计数 |
| `V1-control.log` … `V8-FAST_CCU_BARRIER.log` | 第五批逐轮记录 |
| `w1.log`、`W1-gui-env.log` | 启动项生效之后，按平时方式启动的验证（0/16） |
| `C0-FAST_SYNC-replicate.log` | "关 FastSync"的另一次 12 轮记录（0/12）；这一组没有做锁屏核对，只作参考 |
| `bench.jsonl` | 性能压力原始数据，每行是一次 8 秒的测量 |
| `upstream-issue.md` | 提交给幻梦仓库的议题（#4）正文留档 |

逐轮记录里的时间是协调世界时，比平板本地时间早 8 小时。两张花屏原图含个人聊天内容，没有入库。

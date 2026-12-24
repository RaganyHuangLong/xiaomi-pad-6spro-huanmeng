# 幻梦分支的适配与构建脚本（2026-12-23 实跑）

来龙去脉见 [docs/huanmeng-switch.md](../../docs/huanmeng-switch.md)。这是当天在本机实际跑的那一套。入库时只把写死的本机用户名路径换成了 `$HOME`，其余一个字没动。

它们**会编一小时、不会碰平板**（上机的 fastboot 命令见文档第 8 节）。

## 它们假设的目录

脚本里的路径是按我的目录写的，换机器要改。各脚本开头都有说明。

| 位置 | 是什么 |
|---|---|
| `$HOME/Documents/host-deploy/pad6spro/tools/scripts/` | 脚本本体（就是本目录这些文件） |
| 同上 `tools/bin/TianoCompress` | 压缩工具，自己编，见文档第 7 节 |
| 同上 `ci/<run>/split/` | 原来上游构建拆出来的 `boot-v4-16gb.img`（固件）和 `vendor_boot-a-macos.img` |
| 同上 `preserved/` | 上游那次的数据种子 `data.dbr`、根卷策略 `policies/`，以及 `after_local.sh` |
| 同上 `local/state/` | 阶段标记、日志、Python 3.13 的链接和虚拟环境 |
| 同上 `local/hm/<标签>/` | 成品和核对报告 |
| `$HOME/src/unixnu-huanmeng/` | 幻梦源码（`hm_fetch.py` 摆放）和 `deps/`（当本地模块用的驱动） |
| `$HOME/src/unixnu-local/` | 上游那套源码和构建输出；外部源码、固件检出从这里借 |
| `$HOME/Applications/Xcode-26/Xcode-26.3.0.app` | 构建用的 Xcode |
| `$HOME/Downloads/UniXNU-ipsw/UniversalMac_27.3_26C5035r_Restore.ipsw` | 系统安装镜像 |
| `$HOME/Downloads/sheng-rom-OS3.0.306.0/extract/…/images/` | 原厂线刷包解出来的 `vendor_boot.img`、`recovery.img` |

`hm_build.sh` 开头可以用环境变量改源码目录、上游目录、Xcode 和 IPSW 的位置（`UNIXNU_HM_SRC`、`UNIXNU_LOCAL_SRC`、`UNIXNU_LOCAL_XCODE`、`UNIXNU_LOCAL_IPSW`）。

## 顺序

```bash
python3 hm_fetch.py repos-sync.20261223.local.json ~/src/unixnu-huanmeng --jobs 6   # 1 取源码
bash hm_build.sh fetch        # 2 选配置、取外部源码
HM_TUNE16G=1 bash hm_build.sh tree    # 3 适配 + 组装构建树 + 预取输入
HM_TUNE16G=1 bash hm_build.sh build   # 4 编内核和负载（断网，机器满载）
bash hm_finish.sh hm23d       # 5 核对 → 与原固件组成一对 → 做 recovery 镜像
```

- `HM_TUNE16G=1`：文件句柄上限改成 98304（16GB 机型）。`HM_NO_ALS=1`：启动参数去掉 `als=2`。第 3、4 步要带同一个值。
- `HM_TUNE16G`、`HM_NO_ALS` 都是"不带就不做"，`hm_adapt.py --check` 会核对。
- 每个阶段成功后留标记，重跑自动跳过；要重做加 `--force`。`bash hm_build.sh status` 看进度。

## 不在本目录里的

- 数据种子 `data.dbr` 和根卷策略（公钥、三个签名头）。来自你自己的上游构建，新内核要靠它们才认已装好的系统卷。
- 固件 `boot-v4-16gb.img`。
- `TianoCompress`（二进制，按文档第 7 节自己编）。
- `after_local.sh` 调用的三个做镜像脚本（`make_recovery_v1.py`、`make_variant.py`、`wrap_avb.py`）和上机用的包装脚本。它们属于另一条线的记录，没有放进来；镜像要满足的四条规则见文档第 7 节。
- 原厂镜像、苹果 IPSW、任何上游代码。

## 各文件

| 文件 | 干什么 |
|---|---|
| `hm_fetch.py` | 按清单把 41 个仓库摆到一个目录，每仓检出锁定的提交；联网前探路 |
| `repos-sync.20261223.local.json` | 清单：各 fork 的 `huanmeng/20261223` 分支头 + 主仓记的子模块锁定 |
| `hm_adapt.py` | 适配这台平板的 12 处改动；`--check` 只核对不改 |
| `hm_precache.py` | 把编到一半才会下载的输入提前取好并核对 |
| `hm_build.sh` | `fetch` / `tree` / `build` / `status` 四个阶段，每阶段在独立进程里跑，`build` 阶段断网 |
| `hm_verify.py` | 核对负载：公钥、签名头、种子、数据卷编号、启动参数、附加件 |
| `hm_assemble.py` | 负载装进原厂 `vendor_boot` 的内存盘槽，与原固件凑成一对 |
| `hm_finish.sh` | 编完以后一条龙：核对 → 组装 → 做 recovery 镜像 |
| `after_local.sh` | 做 recovery 镜像的三步（v1 → regionfull → AVB） |
| `payload_args.py` | 只改负载里 `unixnu.toml` 的开机参数，不重编。做备用版本 `m` 时用的 |
| `local_build.sh` | 上游 `macos-lab` 流程的本机版，照云端工作流逐步翻译。换底座之前写的，完整编译没跑过 |
| `aria2c-sysdns` | 给 `xcodes` 用的 aria2 包装脚本（`--async-dns=false`） |

`hm_adapt.py`、`hm_precache.py`、`hm_verify.py` 用了 `tomllib`，要 Python 3.11 以上；`hm_verify.py` 还要在装了 `uefi_firmware` 的环境里跑，`hm_finish.sh` 里用的是工作目录 `local/state/pv/` 下那个虚拟环境。

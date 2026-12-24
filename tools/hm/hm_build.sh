#!/bin/bash
# 幻梦底座：本机按幻梦自己的构建流程编内核和负载。固件不编（用现役那份），不碰平板。
#   hm_build.sh <fetch|tree|build|status> [--force]
# fetch   选配置、取外部源码（只取编内核要的那几项）
# tree    按这台平板适配设备仓（幂等）、组装构建树、把编内核过程中才会联网下载的输入提前取好并核对
# build   编内核和负载（断网跑，漏了输入会当场报错），数据种子绑定成平板上现役那份。机器满载半小时到一小时，开之前先问用户
# 每个阶段在独立进程里跑，输出写在本机状态目录的 logs/ 下；成功后留标记，重跑自动跳过。
#
# 源码是 20261223 版（各 fork 的 huanmeng/20261223 分支，见 hm_fetch.py 的说明）。
# 照作者自己的构建脚本（工作区 scripts/build-12g-release.sh）的做法：
#   · 主仓里记的子模块锁定不是作者真正编的那份——他构建时用 --local-module 把 5 个驱动换成更新的版本，
#     外加 SoC 平台包 Sm8550Platform。这里原样照做，路径见 DEPS。
#   · 追加启动参数 dp=3 gpu-acd=1 gpu-ifpc=1 aks-keybag=0。aks-keybag=0 是必须的：新版默认的 1 会让钥匙串
#     换一种包装格式，旧镜像读不了，就没法退回现役系统。
#   · 不设 UNIXNU_BOOT_MENU_THEME（作者用 oc-like）——现役固件是旧版，不认这个主题。
# 与作者不同的：不传 --target RELEASE（那只影响固件）、不带原厂杜比音频调音和 Apple Music 的专有库（都是可选项）。
# 产物：UniXNU/out/sheng/macos-27.3-26C5035r/sheng_macos/{kernel/kernel.macho, payload/payload.img, runtime/}
#       → hm_finish.sh 核对、与现役固件组装、做成 recovery 镜像。
set -euo pipefail
export LC_ALL=en_US.UTF-8

SRC=${UNIXNU_HM_SRC:-$HOME/src/unixnu-huanmeng}
UPSTREAM_DEVICE=${UNIXNU_LOCAL_SRC:-$HOME/src/unixnu-local/device}
TOOLS=$HOME/Documents/host-deploy/pad6spro/tools/scripts
XCODE_DEV=${UNIXNU_LOCAL_XCODE:-$HOME/Applications/Xcode-26/Xcode-26.3.0.app/Contents/Developer}
IPSW=${UNIXNU_LOCAL_IPSW:-$HOME/Downloads/UniXNU-ipsw/UniversalMac_27.3_26C5035r_Restore.ipsw}
STATE=$HOME/Documents/host-deploy/pad6spro/local/state
PROFILE=macos-27.3-26C5035r
WORK=$SRC/UniXNU/out/sheng/$PROFILE/sheng_macos
# 作者构建时用本地模块覆盖的 6 样（名字=目录）
DEPS=$SRC/deps
LOCAL_MODULES=(
  "ArmDTPlatform=$DEPS/ArmDTPlatform"
  "QcomDwc3=$DEPS/QcomDwc3"
  "GopFramebuffer=$DEPS/GopFramebuffer"
  "Ath12kWifi=$DEPS/Ath12kWifi"
  "QcomIris=$DEPS/QcomIris"
  "kit:Sm8550Platform=$SRC/UniXNU-sm8550-common/kits/Sm8550Platform"
)
# 追加的启动参数（与作者相同）
EXTRA_ARGS=(dp=3 gpu-acd=1 gpu-ifpc=1 aks-keybag=0)
# HM_TUNE16G=1：板级配置的文件句柄上限改 98304（hm_adapt.py 的 --tune16g）；HM_NO_ALS=1：启动参数去掉 als=2（--no-als）。默认都不做。
# tree 阶段和 build 阶段要带同一个值（build 阶段会核对）
ADAPT_ARGS=()
[ "${HM_TUNE16G:-0}" = 1 ] && ADAPT_ARGS+=(--tune16g)
[ "${HM_NO_ALS:-0}" = 1 ] && ADAPT_ARGS+=(--no-als)
# 平板上已装好的那份数据种子（现役云端那次的沿用件，在 src/unixnu-local/device/preserved/）
SEED=$UPSTREAM_DEVICE/preserved/data.dbr
EXPECT_SEED=b7b1e56b02ede5219d2bfba23b19da7d64302f0b21462b96104f171c4aa939c1

STAGES="fetch tree build"
STAGE=${1:-}
FORCE=0
[ "${2:-}" = "--force" ] && FORCE=1

say() { echo "$(date '+%H:%M:%S')  $*"; }
die() { echo "!! $*" >&2; exit 1; }

# github.com 主站有时被解析到连不上的地址，GitHub 自己的其它服务器也在秒级波动。
# 直连不通时并发试候选地址、最多四轮，只通过 git 的环境配置告诉 git 走哪个地址，不改系统的域名设置。
GITHUB_CANDIDATES="20.27.177.113 20.205.243.166 140.82.112.3 140.82.113.4 140.82.114.4 4.208.26.197"
pick_github() {
  local code ip ok="" direct="" round=0 i tmp last
  [ -s "$STATE/github.resolve" ] && { last=$(cat "$STATE/github.resolve"); GITHUB_CANDIDATES="$last $(echo "$GITHUB_CANDIDATES" | tr ' ' '\n' | grep -v -x "$last" | tr '\n' ' ')"; }
  while [ $round -lt 4 ]; do
    round=$((round + 1))
    code=$(curl -sS -o /dev/null -m 8 -w '%{http_code}' https://github.com/ 2>/dev/null || true)
    direct=$code
    [ "$code" = "200" ] && return 0
    # 并发探测全部候选，各写一个文件，等全部回来再读
    tmp=$(mktemp -d "$STATE/ghprobe.XXXXXX")
    i=0
    for ip in $GITHUB_CANDIDATES; do
      i=$((i + 1))
      ( curl -sS -o /dev/null -m 10 --resolve "github.com:443:${ip}" -w '%{http_code}' https://github.com/ > "$tmp/$i" 2>/dev/null || true ) &
    done
    wait
    i=0
    for ip in $GITHUB_CANDIDATES; do
      i=$((i + 1))
      if [ "$(cat "$tmp/$i" 2>/dev/null)" = "200" ]; then ok=$ip; break; fi
    done
    rm -rf "$tmp"
    [ -n "$ok" ] && break
    say "第 ${round} 轮：github.com 直连（HTTP ${direct}）与候选地址都不通，5 秒后再试"
    sleep 5
  done
  [ -n "$ok" ] || die "github.com 直连不通（HTTP ${direct}），候选地址试了四轮也都不通"
  echo "$ok" > "$STATE/github.resolve"
  # 三条都通过环境变量传给 git：地址改走哪台服务器；备用线路上用 HTTP/1.1（实测 HTTP/2 在这些线路上常报"帧错误"）
  export GIT_CONFIG_COUNT=2
  export GIT_CONFIG_KEY_0=http.curloptResolve
  export GIT_CONFIG_VALUE_0="github.com:443:${ok}"
  export GIT_CONFIG_KEY_1=http.version
  export GIT_CONFIG_VALUE_1=HTTP/1.1
  echo "github.com 直连不通（HTTP ${direct}），git 改走 ${ok}（HTTP/1.1）"
}

build_env() {
  # 与上游那套（local_build.sh 的 build_env）相同的变量，只是源码根、显卡驱动目录不同
  export DEVELOPER_DIR="$XCODE_DEV"
  export UNIXNU_IPSW="$IPSW"
  export UNIXNU_IPSW_JOBS=16
  export UNIXNU_LAB_PASSWORD=password
  export NATIVE_METAL_DIR="$SRC/NativeMetal"
  export UNIXNU_NATIVEMETAL_DIR="$SRC/NativeMetal"
  export CLANG_BIN="$STATE/uefi-toolchain/"
  # 显示驱动构建脚本和无线用户态脚本从这里找 USB-C/DP 控制器与无线的源码（作者的做法）
  export QCOM_DWC3_DIR="$DEPS/QcomDwc3"
  export ATH12K_WIFI_DIR="$DEPS/Ath12kWifi"
  # Python 3.11 以上（系统自带的 3.9 不够）、brew 的 bison 3、cargo
  # rustup 也是 keg-only（不在 PATH），它装的工具链在 ~/.cargo/bin
  export PATH="$STATE/bin:$(brew --prefix rustup)/bin:$HOME/.cargo/bin:$(brew --prefix bison)/bin:$PATH"
  pick_github
  # 网络抖动时让 git 早点失败（低于 2KB/s 持续两分钟就断开），交给各阶段的重试，而不是干等
  local n=${GIT_CONFIG_COUNT:-0}
  export GIT_CONFIG_COUNT=$((n + 2))
  export "GIT_CONFIG_KEY_${n}=http.lowSpeedLimit" "GIT_CONFIG_VALUE_${n}=2000"
  export "GIT_CONFIG_KEY_$((n + 1))=http.lowSpeedTime" "GIT_CONFIG_VALUE_$((n + 1))=120"
}

retry() {
  local what=$1 attempt
  shift
  for attempt in 1 2 3 4 5; do
    if "$@"; then return 0; fi
    [ $attempt -eq 5 ] && die "${what}：五次都没成功"
    say "${what} 第 ${attempt} 次没成功，8 秒后重试"
    sleep 8
  done
}

seed_feeds() {
  # 编内核要用的外部源码（xnu、libplatform、libdispatch、AvailabilityVersions、libpthread、corecrypto-2023、IOStorageFamily、IOHIDFamily）
  # 上游那套已取到的同提交克隆，直接整目录克隆过来（APFS 写时复制：瞬间完成、不占空间），
  # 幻梦的 fetch 见目录已在目标提交上就不再联网。两套锁定相同、目录名规则相同。edk2 只在编固件时用，不搬
  local feeds="$SRC/UniXNU/out/feeds" d head
  mkdir -p "$feeds"
  for d in "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/xnu-* "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/libplatform-* \
           "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/libdispatch-* "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/AvailabilityVersions-* \
           "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/libpthread-* "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/corecrypto-* \
           "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/IOStorageFamily-* "$UPSTREAM_DEVICE"/../UniXNU/out/feeds/IOHIDFamily-*; do
    [ -d "$d/.git" ] || continue
    head=$(git -C "$d" rev-parse HEAD 2>/dev/null || true)
    case "$head" in [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) ;; *) continue;; esac
    if [ ! -e "$feeds/${d##*/}" ]; then
      cp -Rc "$d" "$feeds/${d##*/}"
      echo "  外部源码：从上游那套克隆 → out/feeds/${d##*/}（${head:0:12}）"
    fi
  done
}

local_module_args() {
  # --local-module 的参数；先确认每个目录都在、且是 20261223 的提交（防止拿到旧的）
  local entry name path head
  LOCAL_MODULE_ARGS=()
  for entry in "${LOCAL_MODULES[@]}"; do
    name=${entry%%=*}; path=${entry#*=}
    [ -e "$path" ] || die "本地模块 ${name} 的目录不存在：${path}"
    if git -C "$path" rev-parse HEAD >/dev/null 2>&1; then
      head=$(git -C "$path" rev-parse HEAD)
      case "$head" in
        0ad6457f0da4*|cea6ab39ae79*|3c25590c4a55*|3c88f0102979*|d037ff989b17*|1c97c2882f24*) ;;
        *) die "本地模块 ${name} 不在 20261223 的提交上：${head}";;
      esac
    fi
    LOCAL_MODULE_ARGS+=("--local-module" "$entry")
  done
}

stage_fetch() {
  # 选配置、取外部源码（来源清单里的仓库、子模块的更新）。注意：defconfig 一启动就会先取 SoC 源码（要联网），
  # 所以也要套重试；能从本机克隆的先克隆好
  local dev="$SRC/UniXNU-sheng"
  build_env
  cd "$SRC/UniXNU"
  say "本机已有的源码"
  seed_feeds
  say "defconfig"
  retry "选配置" ./unixnu defconfig sheng_macos_defconfig --os macos-27
  say "fetch"
  # 只取编内核和负载要的来源；不带名字会把固件才用的 edk2 连同它的五个子模块一起取（量大、最容易被网络卡住）
  retry "取外部源码" ./unixnu fetch --os macos-27 sm8550 xnu libplatform libdispatch AvailabilityVersions \
    libpthread corecrypto-2023 IOStorageFamily IOHIDFamily
  say "来源锁文件"
  cat "$dev/unixnu.lock"
}

stage_tree() {
  # 按这台平板适配设备仓（幂等）→ 组装构建树 → 把编内核过程中才会联网下载的输入提前放好（见 hm_precache.py）
  build_env
  local_module_args
  cd "$SRC/UniXNU"
  say "适配设备仓"
  "$STATE/bin/python3" "$TOOLS/hm_adapt.py" "$SRC" "$UPSTREAM_DEVICE/preserved/policies" ${ADAPT_ARGS[@]+"${ADAPT_ARGS[@]}"}
  say "组装构建树"
  retry "组装构建树" ./unixnu tree --os macos-27 "${LOCAL_MODULE_ARGS[@]}"
  say "预取编内核时要联网下载的输入（显卡输入、设备树源码、网络框架头文件、Mesa 与 Python 包、无线/视频硬解/蓝牙驱动的源码、XNU 公开头文件、Rust 依赖包）"
  "$STATE/bin/python3" "$TOOLS/hm_precache.py" \
    --tree "$WORK/tree" --adreno-inputs "$SRC/UniXNU/scripts/data/adreno-inputs.json" \
    --mesa "$SRC/UniXNU/.cache/mesa-work" --ionet "$SRC/.pre/IONetworkingFamily-188" \
    --ath12k "$DEPS/Ath12kWifi" --ath12k-seed "$SRC/UniXNU-sheng/drivers/Ath12kWifi/deps" \
    --iris "$DEPS/QcomIris" --bluetooth "$SRC/UniXNU-sheng/drivers/QcaBluetooth" \
    --feeds "$SRC/UniXNU/feeds.toml" --profile "$SRC/UniXNU/profiles/os/$PROFILE/profile.toml" \
    --native-metal "$SRC/NativeMetal" --cargo "$(brew --prefix rustup)/bin/cargo" --python "$STATE/bin"
  say "核对（设备仓的适配，连同构建树里的脚本副本）"
  "$STATE/bin/python3" "$TOOLS/hm_adapt.py" "$SRC" "$UPSTREAM_DEVICE/preserved/policies" --tree-scripts "$WORK/tree/scripts" ${ADAPT_ARGS[@]+"${ADAPT_ARGS[@]}"} --check
  say "status"
  ./unixnu status --os macos-27 "${LOCAL_MODULE_ARGS[@]}"
}

stage_build() {
  build_env
  # 断网开关：该取的都已在 tree 阶段取好并核对过。构建中再有联网（说明还有漏掉的输入）就立刻失败并报出来，
  # 而不是卡在每秒几 KB 的线路上干等。只对本阶段进程及其子进程生效，不改系统设置
  export http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 all_proxy=http://127.0.0.1:9
  export HTTP_PROXY=$http_proxy HTTPS_PROXY=$https_proxy ALL_PROXY=$all_proxy no_proxy=localhost,127.0.0.1
  # 本机 Xcode 26.3 的编译器默认把 iOS 目标定在 ARMv8.0；云端现役那次（Xcode 26.6）和作者的编译器默认在 ARMv8.2 以上，
  # 内核源码（调度、上下文切换、票据锁）是按这个写的，还要求 LSE 原子指令。现役内核反汇编：LSE 696 处、独占读写 88 处。
  # 这个开关让设备仓补丁序列末尾那条本地补丁把目标定到 ARMv8.2（C 和汇编都生效），不改内核源码逻辑、不改构建脚本。
  # 换成 Xcode 26.6 或更新后应去掉这一行
  export XNU_LOCAL_ARMV8_2=1
  [ -f "$SEED" ] || die "缺数据种子 $SEED"
  local sum; sum=$(shasum -a 256 "$SEED" | cut -d' ' -f1)
  [ "$sum" = "$EXPECT_SEED" ] || die "数据种子校验值不对：${sum}"
  echo "数据种子 ${sum}（现役那份）"
  local free; free=$(df -g "$SRC" | tail -1 | awk '{print $4}')
  echo "源码所在卷可用 ${free} GiB"
  [ "$free" -ge 60 ] || die "可用空间不足 60 GiB"
  [ -f "$WORK/tree/.cache/IONetworkingFamily-188/IONetworkController.h" ] || die "构建树还没准备好（先跑 tree 阶段）"
  # 设备仓的适配都还在，构建树里的脚本副本与仓库一致（改过仓库里的脚本、没同步副本就停）
  "$STATE/bin/python3" "$TOOLS/hm_adapt.py" "$SRC" "$UPSTREAM_DEVICE/preserved/policies" --tree-scripts "$WORK/tree/scripts" ${ADAPT_ARGS[@]+"${ADAPT_ARGS[@]}"} --check \
    || die "适配核对不过（先跑 tree 阶段）"
  local_module_args
  local arg args=()
  for arg in "${EXTRA_ARGS[@]}"; do args+=(--kernel-arg "$arg"); done
  cd "$SRC/UniXNU"
  say "build kernel payload（满载，半小时到一小时）"
  ./unixnu build kernel payload --os macos-27 --data-ramdisk "$SEED" \
    "${LOCAL_MODULE_ARGS[@]}" "${args[@]}"
}

run_stage() {
  local name=$1
  type "stage_${name}" >/dev/null 2>&1 || die "没有阶段 ${name}"
  # 标记名带 hm 前缀，与上游那套的标记（local_build.sh）分开
  local mark="$STATE/done.hm.${name}" log="$STATE/logs/hm-${name}.$(date '+%m%d-%H%M%S').log"
  if [ -f "$mark" ] && [ $FORCE -eq 0 ]; then say "跳过 ${name}（已完成；重做加 --force）"; return 0; fi
  mkdir -p "$STATE/logs"
  say "## ${name}  日志 ${log#$STATE/}"
  local rc=0
  # 每个阶段在独立进程里跑（本脚本再调自己一次），阶段里任何一条命令失败都当场停下。
  # 不能写成「(阶段) || rc=$?」或「if (阶段)」：实测这两种写法里子壳内的 set -e 不生效，
  # 中间命令失败会继续往下走、最后照样标记完成
  if /bin/bash "$0" __inner__ "$name" > "$log" 2>&1; then rc=0; else rc=$?; fi
  tail -8 "$log" | cut -c1-220
  if [ $rc -ne 0 ]; then rm -f "$mark"; echo "!! ${name} 失败，退出码 ${rc}；完整日志：${log}"; exit $rc; fi
  touch "$mark"
  say "${name} 完成"
}

mkdir -p "$STATE"
case "$STAGE" in
  __inner__)
    # 内层：只跑一个阶段，把退出码原样交回去
    "stage_${2:-}"
    ;;
  status)
    echo "状态目录 ${STATE}；幻梦源码 ${SRC}"
    for s in $STAGES; do [ -f "$STATE/done.hm.$s" ] && echo "  完成  $s" || echo "  未做  $s"; done
    echo "最近日志:"; ls -t "$STATE/logs" 2>/dev/null | grep '^hm-' | head -5 | sed 's/^/  /'
    ;;
  all)
    for s in $STAGES; do run_stage "$s"; done
    ;;
  fetch|tree|build)
    run_stage "$STAGE"
    ;;
  *)
    sed -n '2,7p' "$0"; exit 2
    ;;
esac

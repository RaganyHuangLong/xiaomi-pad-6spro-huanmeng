#!/bin/bash
# 本机完整构建（照云端 macos-lab.yml 的步骤一步步翻过来；不碰平板）。
#   local_build.sh <阶段|all|status> [--force]
# 阶段：preflight toolchain pin patch seed prepare policies build userdata verify
# 每个阶段成功后在本机状态目录留一个标记，重跑自动跳过已完成的；要重做加 --force。
# 各阶段的输出写在本机状态目录的 logs/ 下。
#
# 这是"云端版"的完整构建：内核、固件、负载全部重新编出来（和只改启动参数的 m 镜像不是一回事）。
# build 阶段会让机器满载一到三小时，先用 status 和 preflight 看清再开。
set -euo pipefail
export LC_ALL=en_US.UTF-8

SRC=${UNIXNU_LOCAL_SRC:-$HOME/src/unixnu-local}
XCODE_DEV=${UNIXNU_LOCAL_XCODE:-$HOME/Applications/Xcode-26/Xcode-26.3.0.app/Contents/Developer}
IPSW=${UNIXNU_LOCAL_IPSW:-$HOME/Downloads/UniXNU-ipsw/UniversalMac_27.3_26C5035r_Restore.ipsw}
IPSW_BYTES=27206093542
STATE=$HOME/Documents/host-deploy/pad6spro/local/state
# 与云端构建逐个核对过的版本
CORE_REF=733ec93c4b6e41e9b08eef71c7062a9f4758418f
NM_PIN=cb6ca421255af4d34d3e05e18195835dc6f2e3f8
UEFI_REF=5ab39e04dc2a06476681588376efde1631f2bb33
# 我们的双系统布局
FIRST_LBA=36649024
LAST_LBA=257741818
DATA_GIB=820
PROFILE=macos-27.3-26C5035r
WORK=$SRC/UniXNU/out/sheng/$PROFILE/sheng_macos
EXPECT_KEY=bef7eb8f61ae5016
EXPECT_SEED=b7b1e56b02ede5219d2bfba23b19da7d64302f0b21462b96104f171c4aa939c1

# 平板上已经装着系统卷，这次只换启动镜像（内核、固件、负载），所以不重建系统卷：
# 与云端实际调用一致（root_storage=false，准备步骤带 --reuse-policies）。stage_userdata 留着，首次安装才用。
# fetch、inputs 两个阶段只是下载（取外部源码、固件子模块、原厂文件、Wi-Fi 驱动源码），可以单独先跑；
# prepare 起才解系统镜像，build 起才满载。
STAGES="preflight toolchain pin patch seed fetch inputs prepare policies build verify"
STAGE=${1:-}
FORCE=0
[ "${2:-}" = "--force" ] && FORCE=1

say() { echo "$(date '+%H:%M:%S')  $*"; }
die() { echo "!! $*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "缺命令 ${1}"; }

# github.com 主站有时被解析到连不上的地址（12-23 实测：系统解析到 20.247.166.64 连接超时，而 GitHub 自己的其它服务器
# 时通时断、秒级波动——12:54 有一轮全部不通，几十秒后 20.205.243.166 又通了）。
# 源码清单里的仓库全在 github.com，所以直连不通时并发试所有候选地址、最多四轮，
# 只通过 git 的环境配置告诉 git 走哪个地址，不改系统的域名设置。上次成功的地址记下来，下次排在最前。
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
  export GIT_CONFIG_COUNT=1
  export GIT_CONFIG_KEY_0=http.curloptResolve
  export GIT_CONFIG_VALUE_0="github.com:443:${ok}"
  echo "github.com 直连不通（HTTP ${direct}），git 改走 ${ok}"
}

build_env() {
  # 只在本脚本里指定 Xcode，不改系统默认
  export DEVELOPER_DIR="$XCODE_DEV"
  export UNIXNU_ROOT="$SRC/UniXNU"
  export UNIXNU_IPSW="$IPSW"
  export UNIXNU_IPSW_JOBS=16
  export UNIXNU_LAB_PASSWORD=password
  export UNIXNU_UNIQUE_CHIP_ID=00000001
  export NATIVE_METAL_DIR="$SRC/NativeMetal"
  export UNIXNU_NATIVEMETAL_DIR="$SRC/NativeMetal"
  export CLANG_BIN="$STATE/uefi-toolchain/"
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

# 取东西的步骤失败多半是网络抖动：隔几秒重试，最多五次（这些步骤重复跑没有副作用）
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

stage_preflight() {
  build_env
  say "Xcode"
  xcodebuild -version | head -2
  echo "clang: $(xcrun clang --version | head -1)"
  echo "iphoneos SDK: $(xcrun --sdk iphoneos --show-sdk-version)"
  say "源码版本"
  for pair in "device:68e6cd9ee1e810fab90b863cbd25fd772b5c3653" "UniXNU:${CORE_REF}" "NativeMetal:${NM_PIN}" "uefi-sheng:${UEFI_REF}"; do
    d=${pair%%:*}; want=${pair#*:}
    got=$(git -C "$SRC/${d}" rev-parse HEAD)
    [ "$got" = "$want" ] || die "${d} 现在是 ${got}，期望 ${want}"
    echo "  ${d}  ${want:0:8}"
  done
  say "工具"
  for t in dtc mformat mcopy ninja rustup unifdef glslangValidator ipsw cmake bison python3 git curl; do
    need "$t"
    printf '  %-16s %s\n' "${t}" "$(command -v "${t}")"
  done
  echo "  bison $(bison --version | head -1)"
  echo "  python3 $(python3 -c 'import sys; print(sys.version.split()[0])')"
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 要 3.11 以上")'
  echo "  rust $(rustc --version 2>/dev/null || echo 未装，由 toolchain 阶段装)"
  local llvm_prefix; llvm_prefix=$(brew --prefix llvm)
  for t in clang llvm-lib llvm-rc llvm-nm llvm-objcopy; do [ -x "${llvm_prefix}/bin/${t}" ] || die "brew llvm 里没有 ${t}"; done
  [ -x "$(brew --prefix lld)/bin/lld-link" ] || die "brew lld 里没有 lld-link"
  say "输入"
  [ -f "$IPSW" ] || die "找不到系统安装镜像 ${IPSW}"
  local size; size=$(stat -f %z "$IPSW")
  [ "$size" = "$IPSW_BYTES" ] || die "系统安装镜像大小 ${size}，期望 ${IPSW_BYTES}"
  echo "  系统安装镜像 $(du -h "$IPSW" | cut -f1)"
  [ -f "$SRC/device/preserved/data.dbr" ] || die "缺沿用件 data.dbr"
  [ -d "$SRC/device/preserved/policies" ] || die "缺沿用件 policies"
  local free; free=$(df -g "$HOME" | tail -1 | awk '{print $4}')
  echo "  家目录所在卷可用 ${free} GiB"
  [ "$free" -ge 150 ] || die "可用空间不足 150 GiB"
  say "预检通过"
}

stage_toolchain() {
  build_env
  mkdir -p "$STATE/bin" "$STATE/uefi-toolchain"
  # Python 3.11 以上
  local py
  for c in /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13; do [ -x "$c" ] && { py=$c; break; }; done
  [ -n "${py:-}" ] || die "没有 3.11 以上的 python"
  ln -sfn "$py" "$STATE/bin/python3"
  echo "python3 -> $py ($("$py" -c 'import sys; print(sys.version.split()[0])'))"
  # 固件用的工具目录（照云端：brew 的 clang 与 lld-link 软链到一处）
  local llvm_prefix; llvm_prefix=$(brew --prefix llvm)
  for t in clang llvm-lib llvm-rc llvm-nm llvm-objcopy; do ln -sfn "${llvm_prefix}/bin/${t}" "$STATE/uefi-toolchain/${t}"; done
  ln -sfn "$(brew --prefix lld)/bin/lld-link" "$STATE/uefi-toolchain/lld-link"
  ls -l "$STATE/uefi-toolchain" | awk '{print "  " $9 " -> " $11}'
  # Rust（NativeMetal 没有 rust-toolchain.toml，用 stable）
  rustup toolchain install stable --profile minimal --component rust-src
  rustup default stable
  echo "rust $(rustc --version)  cargo $(cargo --version)"
  # 核对策略用的 Python 包
  python3 -m venv "$STATE/pv"
  "$STATE/pv/bin/pip" install -q --disable-pip-version-check uefi_firmware
  "$STATE/pv/bin/python" -c 'import uefi_firmware; print("uefi_firmware 可用")'
}

stage_pin() {
  build_env
  # 显卡驱动钉到现役那次构建用的提交（云端工作流的做法：三处都钉）
  local d
  for d in "$SRC/NativeMetal" "$SRC/device/drivers/NativeMetal" "$SRC/UniXNU/drivers/NativeMetal"; do
    [ -d "$d" ] || continue
    git -C "$d" rev-parse --git-dir >/dev/null 2>&1 || continue
    if ! git -C "$d" cat-file -e "${NM_PIN}^{commit}" 2>/dev/null; then
      git -C "$d" fetch -q --depth=1 origin "$NM_PIN" || git -C "$d" fetch -q --deepen=50 origin main
    fi
    git -C "$d" checkout -q "$NM_PIN"
    echo "  ${d#$SRC/} -> $(git -C "$d" rev-parse --short HEAD)"
  done
}

stage_patch() {
  # 双系统补丁：根卷分区名、macOS 分区真实起止、数据区大小（与云端工作流同一段逻辑）
  MACOS_FIRST_LBA=$FIRST_LBA MACOS_LAST_LBA=$LAST_LBA DATA_GIB=$DATA_GIB python3 - "$SRC" <<'PYTHON'
import os, re, sys
from pathlib import Path

src = Path(sys.argv[1])
old = 'static const char wanted[] = "userdata";'
new = 'static const char wanted[] = "macos";'
hits = []
for repo in ('device', 'UniXNU'):
    hits += [p for p in (src / repo).rglob('RootLayout.h') if old in p.read_text(errors='replace')]
for p in hits:
    p.write_text(p.read_text().replace(old, new))
    print('分区名补丁:', p.relative_to(src))
if not hits:
    print('分区名补丁: 已打过')
first_in = os.environ.get('MACOS_FIRST_LBA', '').strip()
last_in = os.environ.get('MACOS_LAST_LBA', '').strip()
board = src / 'device' / 'board.toml'
t = board.read_text()
changed = False
if first_in or last_in:
    assert first_in.isdigit() and last_in.isdigit(), 'first/last lba must be integers'
    first, last = int(first_in), int(last_in)
    assert 0 < first <= last < 1 << 32
    m = re.search(r'(\["userdata"\]\s*\n"first_lba" = )(\d+)(\s*\n"last_lba" = )(\d+)', t)
    assert m, 'board.toml [userdata] block not found'
    t = t[:m.start(2)] + str(first) + t[m.end(2):m.start(4)] + str(last) + t[m.end(4):]
    changed = True
    print('分区起止:', m.group(2), '->', first, ';', m.group(4), '->', last,
          '(', (last - first + 1) * 4096 / 2**30, 'GiB )')
gib = os.environ.get('DATA_GIB', '').strip()
if gib:
    assert gib.isdigit() and 3 <= int(gib) <= 1024
    m = re.search(r'\["os_overrides"\s*\.\s*"macos-27\.3-26C5035r"\s*\.\s*"payload"\s*\.\s*"runtime"\s*\]', t)
    assert m, 'macOS payload.runtime table not found in board.toml'
    i = m.end()
    m = re.search(r'"data_gib" = (\d+)', t[i:])
    assert m, 'macOS data_gib not found'
    s = i + m.start(1)
    t = t[:s] + gib + t[i + m.end(1):]
    changed = True
    print('数据区:', m.group(1), '->', gib, 'GiB')
if changed:
    board.write_text(t)
PYTHON
  grep -rn 'wanted\[\]' "$SRC/device" "$SRC/UniXNU" --include=RootLayout.h | sed "s|$SRC/||"
  git -C "$SRC/device" status --short | head -8
}

stage_seed() {
  # 沿用平板上已装好的那一次的数据种子（重启后原来的数据才续得上）
  mkdir -p "$WORK/runtime"
  cp -f "$SRC/device/preserved/data.dbr" "$WORK/runtime/data.dbr"
  local sum; sum=$(shasum -a 256 "$WORK/runtime/data.dbr" | cut -d' ' -f1)
  [ "$sum" = "$EXPECT_SEED" ] || die "种子校验值不对：${sum}"
  echo "种子已就位 $sum"
}

stage_fetch() {
  # 选配置、取外部源码（来源清单里的仓库、子模块的更新），并写下来源锁文件 unixnu.lock
  build_env
  cd "$SRC/UniXNU"
  say "defconfig"
  ./unixnu defconfig sheng_macos_defconfig -D ../device --os macos-27
  say "fetch"
  retry "取外部源码" ./unixnu fetch --os macos-27
  say "来源锁文件"
  cat "$SRC/device/unixnu.lock"
}

stage_inputs() {
  # 固件按需的四个子模块（board.toml [firmware].submodules），与固件构建时那一步同一条命令
  build_env
  retry "固件子模块" git -C "$SRC/uefi-sheng" submodule update --init --depth 1 -- \
    Common/Mu Common/Mu_OEM_Sample Silicium-ACPI Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl
  git -C "$SRC/uefi-sheng" submodule status | cut -c1-110
  # 原厂专有文件（按清单逐个下载并校验）
  retry "原厂文件" python3 "$SRC/device/scripts/extract-files.py" --device "$SRC/device"
  python3 "$SRC/device/scripts/extract-files.py" --device "$SRC/device" --check
  # Wi-Fi 驱动源码（Linux 稳定树的一部分、wpa_supplicant、freebsd-src 的一部分）
  retry "Wi-Fi 驱动源码" python3 "$SRC/device/drivers/Ath12kWifi/tools/fetch-sources.py"
  echo "原厂文件: $(find "$SRC/device/.cache/firmware" -type f 2>/dev/null | wc -l | tr -d ' ') 个；Wi-Fi 源: $(ls "$SRC/device/drivers/Ath12kWifi/deps" 2>/dev/null | tr '\n' ' ')"
}

stage_prepare() {
  build_env
  cd "$SRC/UniXNU"
  say "prepare-macos-install"
  cd "$SRC/device"
  python3 scripts/prepare-macos-install.py --reuse-policies
}

stage_policies() {
  # 新内核必须认平板上已刷进去的系统镜像：把现役那次的公钥和签名头交给本次构建
  local dest="$WORK/tree/build/verified-root-${PROFILE##*-}"
  mkdir -p "$dest"
  cp -R "$SRC/device/preserved/policies/." "$dest/"
  rm -f "$dest/IMPORTED.json"
  ls -la "$dest"/*
}

stage_build() {
  build_env
  cd "$SRC/device"
  scripts/package.sh \
    --os macos-27 \
    --page-size 16k \
    --ram 16gb \
    --gpu-backend native \
    --unixnu ../UniXNU \
    --uefi ../uefi-sheng
}

stage_userdata() {
  # 不在默认顺序里：只有首次安装、要把系统卷写进可写数据区时才需要（云端 root_storage=true 那种）
  build_env
  cd "$SRC/UniXNU"
  python3 - <<'PYTHON'
import subprocess, sys
sys.path.insert(0, 'scripts')
from unixnu.cli import parser
from unixnu.config import Context
ctx = Context(parser().parse_args(['build', 'userdata', '-D', '../device', '--os', 'macos-27']))
objects = []
for window in ctx.board['userdata']['windows']:
    name = window['name']
    objects += ['--object', f'{name}.vroot={ctx.tree}/build/verified-root-{name}/hashes.bin']
subprocess.run(['./unixnu', 'build', 'userdata', '--os', 'macos-27', *objects], check=True)
PYTHON
}

stage_verify() {
  # 新启动镜像里的公钥必须是现役那把，产物里的种子必须和现役逐字节相同
  mkdir -p "$WORK/artifacts"
  cp -f "$WORK"/boot/boot*.img "$WORK/payload/payload.img" "$WORK/kernel/kernel.macho" "$WORK/package.manifest.json" "$WORK/artifacts/"
  cp -f "$WORK/runtime/data.dbr" "$WORK/artifacts/"
  "$STATE/pv/bin/python" -I "$SRC/device/preserved/extract_policies.py" --boot "$WORK/artifacts/boot-16gb.img" \
    --shipped "$SRC/device/scripts/policies/$PROFILE" --out "$STATE/extracted" > "$STATE/extract.log" 2>&1 || { cat "$STATE/extract.log"; die "读不出策略"; }
  cat "$STATE/extract.log"
  local key; key=$(sed -n 's/^公钥摘要 \([0-9a-f]*\)….*/\1/p' "$STATE/extract.log")
  [ "$key" = "$EXPECT_KEY" ] || die "公钥摘要是 ${key}，期望 ${EXPECT_KEY}：这次构建不能用"
  local sum; sum=$(shasum -a 256 "$WORK/artifacts/data.dbr" | cut -d' ' -f1)
  [ "$sum" = "$EXPECT_SEED" ] || die "产物里的种子校验值不对：${sum}"
  say "成品"
  for f in "$WORK"/artifacts/*; do printf '  %-28s %11s  %s\n' "${f##*/}" "$(stat -f %z "$f")" "$(shasum -a 256 "$f" | cut -d' ' -f1)"; done
  echo "构建保住了现役的种子和根卷策略"
}

run_stage() {
  local name=$1
  type "stage_${name}" >/dev/null 2>&1 || die "没有阶段 ${name}"
  local mark="$STATE/done.${name}" log="$STATE/logs/${name}.$(date '+%m%d-%H%M%S').log"
  if [ -f "$mark" ] && [ $FORCE -eq 0 ]; then say "跳过 ${name}（已完成；重做加 --force）"; return 0; fi
  mkdir -p "$STATE/logs"
  say "## ${name}  日志 ${log#$STATE/}"
  local rc=0
  # 每个阶段在独立进程里跑（本脚本再调自己一次），阶段里任何一条命令失败都当场停下。
  # 不能写成「(阶段) || rc=$?」或「if (阶段)」：实测这两种写法里子壳内的 set -e 不生效，
  # 中间命令失败会继续往下走、最后照样标记完成（12-23 钉显卡驱动那步就这样漏过一次）
  if /bin/bash "$0" __inner__ "$name" > "$log" 2>&1; then rc=0; else rc=$?; fi
  tail -6 "$log" | cut -c1-220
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
    echo "状态目录 $STATE"
    for s in $STAGES; do [ -f "$STATE/done.$s" ] && echo "  完成  $s" || echo "  未做  $s"; done
    echo "最近日志:"; ls -t "$STATE/logs" 2>/dev/null | head -5 | sed 's/^/  /'
    ;;
  all)
    for s in $STAGES; do run_stage "$s"; done
    ;;
  preflight|toolchain|pin|patch|seed|fetch|inputs|prepare|policies|build|userdata|verify)
    run_stage "$STAGE"
    ;;
  *)
    sed -n '2,9p' "$0"; exit 2
    ;;
esac

#!/bin/bash
# 幻梦版编完以后：核对负载 → 与现役固件组成"拆开的一对" → 做成 recovery 镜像。不碰平板。
#   hm_finish.sh <标签> [--window-huanmeng]
# 产物在 pad6spro/local/hm/<标签>/：
#   verify.txt            核对报告（公钥、签名头、数据种子、数据卷编号、启动参数、附加件与现役的对比）
#   addon-added.txt       幻梦附加件比现役多出来的文件（开机时会写进 macOS 数据区）；addon-removed.txt 反之
#   split/                拆开的一对（现役固件原样＋装着幻梦负载的 vendor_boot）
#   recovery/             recovery-v1r-16gb-<标签>.img（临时启动用）与 .avb.img（刷 recovery_b 用）
# 任何一步核对不过就停，不留成品。
set -euo pipefail
export LC_ALL=en_US.UTF-8

TAG=${1:-}
[ -n "$TAG" ] || { sed -n '2,9p' "$0"; exit 2; }
P=$HOME/Documents/host-deploy/pad6spro
SRC=$HOME/src/unixnu-huanmeng
WORK=$SRC/UniXNU/out/sheng/macos-27.3-26C5035r/sheng_macos
OUT=$P/local/hm/$TAG
STATE=$P/local/state
CURRENT=$P/ci/50841521269/split/vendor_boot-a-macos.img
FIRMWARE=$P/ci/50841521269/split/boot-v4-16gb.img
STOCK=$HOME/Downloads/sheng-rom-OS3.0.306.0/extract/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images/vendor_boot.img

say() { echo "$(date '+%H:%M:%S')  $*"; }
die() { echo "!! $*" >&2; exit 1; }

[ -f "$WORK/payload/payload.img" ] || die "还没有负载 ${WORK}/payload/payload.img"
[ -e "$WORK/payload/.build-pending" ] && die "负载的构建没有正常结束（有 .build-pending 标记），不能用"
[ -f "$WORK/runtime/inputs.json" ] || die "缺 ${WORK}/runtime/inputs.json"
[ -f "$FIRMWARE" ] || die "缺现役固件 ${FIRMWARE}"
[ -f "$STOCK" ] || die "缺原厂 vendor_boot ${STOCK}"
[ -e "$OUT" ] && die "${OUT} 已存在（换个标签，或确认后删掉它）"
mkdir -p "$OUT"

say "核对负载"
"$STATE/pv/bin/python" -I "$P/tools/scripts/hm_verify.py" "$WORK/payload/payload.img" \
  --board "$SRC/UniXNU-sheng/board.toml" --extra 'dp=3,gpu-acd=1,gpu-ifpc=1,aks-keybag=0' \
  --current "$CURRENT" --dump "$OUT/payload-files" \
  > "$OUT/verify.txt" 2>&1 || { cat "$OUT/verify.txt"; die "负载核对不过"; }
cat "$OUT/verify.txt"
say "数据卷编号（构建记录）"
grep -o '"data_volume_uuid": *"[^"]*"' "$WORK/runtime/inputs.json"
grep -q '546CF687-2B07-49A0-B65A-147BE7CEC52D' "$WORK/runtime/inputs.json" || die "构建记录里的数据卷编号不是本机 Data 卷"

say "与现役固件组成拆开的一对"
"$STATE/bin/python3" "$P/tools/scripts/hm_assemble.py" --payload "$WORK/payload/payload.img" \
  --firmware "$FIRMWARE" --stock-vendor-boot "$STOCK" --out "$OUT/split"

say "做成 recovery 镜像"
bash "$P/preserved/after_local.sh" "$OUT" "$TAG" | tee "$OUT/recovery-summary.txt"

say "== 完成：${OUT}"

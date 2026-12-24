#!/bin/bash
# 本机改完负载后的后续：拿现成的"拆开的一对"做 v1 基准 → 整段设备树区＋负载 → 包 AVB → 汇总校验值。不碰平板。
#   after_local.sh <目录> <标签>      目录里要有 split/boot-v4-16gb.img 和 split/vendor_boot-a-macos.img
set -u
OUT=$1; TAG=$2
P=$HOME/Documents/host-deploy/pad6spro
T=$P/github/xiaomi-pad-6spro-dualboot/tools
IMG=$HOME/Downloads/sheng-rom-OS3.0.306.0/extract/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images
PY=/usr/bin/python3
say() { echo "$(date '+%H:%M:%S')  $*"; }
step() { say "## $1"; shift; "$@" > "$OUT/step.log" 2>&1; rc=$?; tail -2 "$OUT/step.log" | cut -c1-200; [ $rc -eq 0 ] || { echo "!! 退出码 ${rc}"; tail -15 "$OUT/step.log"; exit 1; }; }

for f in "$OUT/split/boot-v4-16gb.img" "$OUT/split/vendor_boot-a-macos.img"; do
  [ -f "$f" ] || { echo "!! 缺 $f"; exit 1; }
done
[ -e "$OUT/recovery-v1" ] || step "v1 基准" $PY -I "$T/make_recovery_v1.py" --kernel-from "$OUT/split/boot-v4-16gb.img" --payload-from "$OUT/split/vendor_boot-a-macos.img" --stock-vendor-boot "$IMG/vendor_boot.img" --stock-dtbo "$IMG/dtbo.img" --reference-boot "$OUT/split/boot-v4-16gb.img" --out "$OUT/recovery-v1"
mkdir -p "$OUT/recovery"
step "整段设备树区＋负载" $PY -I "$T/make_variant.py" --base "$OUT/recovery-v1/recovery-v1-16gb.img" --kind regionfull --stock-vendor-boot "$IMG/vendor_boot.img" --out "$OUT/recovery/recovery-v1r-16gb-$TAG.img"
step "包 AVB" $PY -I "$T/wrap_avb.py" --data "$OUT/recovery/recovery-v1r-16gb-$TAG.img" --stock-recovery "$IMG/recovery.img" --out "$OUT/recovery"
say "== 成品（${TAG}）=="
for f in "$OUT/recovery/recovery-v1r-16gb-$TAG.img" "$OUT/recovery/recovery-v1r-16gb-$TAG.avb.img"; do
  printf '%-44s %11s  %s\n' "${f#$OUT/}" "$(stat -f %z "$f")" "$(shasum -a 256 "$f" | cut -d' ' -f1)"
done
echo "RECOVERY_IMG=$OUT/recovery/recovery-v1r-16gb-$TAG.avb.img"
echo "RECOVERY_IMG_SHA256=$(shasum -a 256 "$OUT/recovery/recovery-v1r-16gb-$TAG.avb.img" | cut -d' ' -f1)"
echo "RAMBOOT_IMG=$OUT/recovery/recovery-v1r-16gb-$TAG.img"
echo "RAMBOOT_IMG_SHA256=$(shasum -a 256 "$OUT/recovery/recovery-v1r-16gb-$TAG.img" | cut -d' ' -f1)"

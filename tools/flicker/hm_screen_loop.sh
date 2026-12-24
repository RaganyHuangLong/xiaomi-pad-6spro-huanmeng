#!/bin/bash
# 在平板上循环截真实屏幕（缩小成 jpg），同时记一行显卡/显示计数器。
#   hm_screen_loop.sh <输出目录> <秒数> <间隔秒>
# 文件名 shot-<时分秒>.jpg，计数器写进 counters.log。
out=$1; secs=${2:-300}; gap=${3:-3}
mkdir -p "$out"
end=$(( $(date +%s) + secs ))
n=0
echo "开始 $(date '+%H:%M:%S') 秒数=$secs 间隔=$gap" >> "$out/counters.log"
while [ "$(date +%s)" -lt "$end" ]; do
  t0=$(date +%s)
  ts=$(date +%H%M%S)
  # screencapture 不认点开头的文件名，临时图用普通名字、绝对路径
  screencapture -x "$out/tmp-$ts.png" 2>>"$out/counters.log"
  if sips -Z 1524 -s format jpeg -s formatOptions 60 "$out/tmp-$ts.png" --out "$out/shot-$ts.jpg" >/dev/null 2>&1; then
    n=$((n + 1))
  fi
  rm -f "$out/tmp-$ts.png"
  {
    printf '%s ' "$ts"
    sysctl -n kern.unixnu_disp_diag | grep '^\[direct scanout\]\|^\[dpu9 ubwc\]\|^\[mfb c2\]\|^\[gpu ifpc\]\|^\[disp standby\]\|^\[sleep\] stage\|^\[backlight\|^\[disp pm\]\|^\[thermal\]' | tr '\n' ' ' | cut -c1-900
    echo
  } >> "$out/counters.log"
  took=$(( $(date +%s) - t0 ))
  wait=$(( gap - took )); [ "$wait" -lt 0 ] && wait=0
  sleep "$wait"
done
echo "结束 $(date '+%H:%M:%S') 张数=$n" >> "$out/counters.log"

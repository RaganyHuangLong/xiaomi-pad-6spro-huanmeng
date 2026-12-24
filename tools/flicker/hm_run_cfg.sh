#!/bin/bash
# 一组对照：确认屏幕没锁 → 重启测试 Chrome（带给定环境变量/开关）→ 等 14 秒 → 关开消息面板 N 轮数花屏块 → 汇总 → 再确认屏幕没锁。
#   ROUNDS=16 bash hm_run_cfg.sh <标签> [KEY=VALUE …] [-- Chrome 开关 …]
# 连不上平板、或开跑时屏幕锁着，直接退出不跑（锁屏后对照组也不花，结果全是假的 0）。
set -u
L=${1:?标签}; shift
KEYF=$HOME/.ssh/id_ed25519_pad6spro
pad() { ssh -i "$KEYF" -o BatchMode=yes -o ConnectTimeout=8 "${PAD_SSH:?请先 export PAD_SSH=用户名@平板地址}" "$1" 2>/dev/null; }
lockstate() {  # 输出：没锁 / 锁屏 / 连不上
  local s; s=$(pad 'ioreg -n Root -d1')
  if [ -z "$s" ]; then echo 连不上
  elif echo "$s" | grep -q '"CGSSessionScreenIsLocked"=Yes'; then echo 锁屏
  else echo 没锁; fi
}
ifpc() { pad 'sysctl -n kern.unixnu_disp_diag' | grep '^\[gpu ifpc\]' | grep -oE 'pauses=[0-9]+'; }
pad true || { echo "[$L] 连不上平板（看 PAD_SSH、平板上的远程登录、屏幕亮没亮）"; exit 1; }
ls0=$(lockstate)
echo "[$L] 开跑 $(date +%T) 屏幕：$ls0  $(ifpc)"
[ "$ls0" = 没锁 ] || { echo "[$L] 屏幕锁着，对照组也不会花，不跑"; exit 1; }
bash /tmp/hm-tools/hm_relaunch.sh "$@" | cut -c1-200
perl -e 'select(undef,undef,undef,14)'
# 调试口起来了没
ok=0
for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -m 3 http://127.0.0.1:9333/json/version >/dev/null 2>&1 && { ok=1; break; }; perl -e 'select(undef,undef,undef,2)'; done
[ "$ok" = 1 ] || { echo "[$L] 调试口没起来"; exit 1; }
cd /tmp/hm-tools && node hm_toggle.mjs "${ROUNDS:-16}" 2500 "$L" > "/tmp/hm-shots/toggle/$L.summary" 2>&1
echo "[$L] $(tail -1 /tmp/hm-shots/toggle/$L.summary)"
echo "[$L] 花屏轮数 $(grep -c '← 花了' "/tmp/hm-shots/toggle/$L.log") / ${ROUNDS:-16}"
ls1=$(lockstate)
echo "[$L] 收尾 $(date +%T) 屏幕：$ls1  $(ifpc)"
[ "$ls1" = 没锁 ] || echo "[$L] 注意：收尾时屏幕不是没锁状态，本组结果可能无效"

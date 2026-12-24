#!/bin/bash
# 重启平板上的测试 Chrome，保留配置目录（里面有登录状态），可以带显卡驱动的环境变量开关和 Chrome 开关。
#   hm_relaunch.sh [KEY=VALUE …] [-- Chrome 开关 …]
# 环境变量用 open --env 传（Chrome 的显卡子进程会继承）。只认 /tmp/hm-chrome-test 这个实例，不碰别的 Chrome。
set -u
KEY=$HOME/.ssh/id_ed25519_pad6spro
ENVS=""; FLAGS=""; stage=env
for a in "$@"; do
  if [ "$a" = "--" ]; then stage=flags; continue; fi
  if [ "$stage" = env ]; then ENVS="$ENVS $a"; else FLAGS="$FLAGS $a"; fi
done
ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=8 ${PAD_SSH:?请先 export PAD_SSH=用户名@平板地址} "bash -s -- '$ENVS' '$FLAGS'" <<'REMOTE'
set -u
ENVS=${1:-}; FLAGS=${2:-}
pkill -f "user-data-dir=/tmp/hm-chrome-test" 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do pgrep -f "user-data-dir=/tmp/hm-chrome-test" >/dev/null || break; perl -e 'select(undef,undef,undef,0.5)'; done
pgrep -f "user-data-dir=/tmp/hm-chrome-test" >/dev/null && pkill -9 -f "user-data-dir=/tmp/hm-chrome-test"
openArgs=(-na "Google Chrome")
for kv in $ENVS; do openArgs+=(--env "$kv"); done
URL="https://www.douyin.com/jingxuan"
# shellcheck disable=SC2086  开关就是要拆词的
open "${openArgs[@]}" --args --user-data-dir=/tmp/hm-chrome-test --no-first-run --no-default-browser-check --remote-debugging-port=9333 --autoplay-policy=no-user-gesture-required --window-size=2400,1500 $FLAGS "$URL"
echo "已重启测试 Chrome（保留配置） 环境变量[$ENVS] 开关[$FLAGS]（$(date '+%H:%M:%S')）"
REMOTE

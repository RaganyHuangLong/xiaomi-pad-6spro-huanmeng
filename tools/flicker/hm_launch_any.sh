#!/bin/bash
# 启动/重启平板上另一个测试 Chrome（自己指定配置目录和调试口，可以带显卡驱动的环境变量开关）。
#   hm_launch_any.sh <配置目录> <调试口> <网址> [KEY=VALUE …] [-- 开关 …]
# 例：hm_launch_any.sh /tmp/hm-chrome-test2 9334 https://www.douyin.com/jingxuan?modal_id=… NATIVE_METAL_DISABLE_UBWC=1 -- --disable-gpu-rasterization
# 环境变量用 open --env 传进去（Chrome 的显卡子进程会继承）；只按配置目录名认实例，不碰用户自己的 Chrome。
set -u
KEY=$HOME/.ssh/id_ed25519_pad6spro
DIR=${1:?配置目录}; PORT=${2:?调试口}; URL=${3:?网址}
shift 3
ENVS=""; FLAGS=""
stage=env
for a in "$@"; do
  if [ "$a" = "--" ]; then stage=flags; continue; fi
  if [ "$stage" = env ]; then ENVS="$ENVS $a"; else FLAGS="$FLAGS $a"; fi
done
ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=8 ${PAD_SSH:?请先 export PAD_SSH=用户名@平板地址} "bash -s -- '$DIR' '$PORT' '$URL' '$ENVS' '$FLAGS'" <<'REMOTE'
set -u
DIR=$1; PORT=$2; URL=$3; ENVS=${4:-}; FLAGS=${5:-}
pkill -f "user-data-dir=$DIR" 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -f "user-data-dir=$DIR" >/dev/null || break; perl -e 'select(undef,undef,undef,0.5)'; done
pgrep -f "user-data-dir=$DIR" >/dev/null && pkill -9 -f "user-data-dir=$DIR"
rm -rf "$DIR"; mkdir -p "$DIR"
openArgs=(-na "Google Chrome")
for kv in $ENVS; do openArgs+=(--env "$kv"); done
# shellcheck disable=SC2086  开关就是要拆词的
open "${openArgs[@]}" --args --user-data-dir="$DIR" --no-first-run --no-default-browser-check --remote-debugging-port="$PORT" --autoplay-policy=no-user-gesture-required --window-size=2400,1500 $FLAGS "$URL"
echo "已启动：配置 $DIR 调试口 $PORT 环境变量[$ENVS] 开关[$FLAGS]（$(date '+%H:%M:%S')）"
REMOTE

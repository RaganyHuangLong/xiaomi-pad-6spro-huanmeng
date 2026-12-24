#!/bin/bash
# 把平板上截的真实屏幕取回 Mac 并打花屏分。
#   hm_fetch_score.sh <平板上的目录> <Mac 上的目录> [--top N]
set -u
KEY=$HOME/.ssh/id_ed25519_pad6spro
R=${1:?平板目录}; L=${2:?本地目录}
mkdir -p "$L"
rsync -a -e "ssh -i $KEY -o BatchMode=yes -o ConnectTimeout=8" --include='shot-*.jpg' --include='counters.log' --exclude='*' "${PAD_SSH:?请先 export PAD_SSH=用户名@平板地址}:$R/" "$L/" 2>&1 | tail -2
echo "本地张数：$(/bin/ls "$L" | grep -c '^shot-')"
echo "=== 花屏分"
PYTHONUTF8=1 /usr/bin/python3 /tmp/hm-tools/hm_speckle.py "$L" "$@"

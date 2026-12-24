#!/bin/bash
# 性能对比：对照、关 FastSync 交替各两遍；每组重启测试 Chrome 后，"合成压力""画布压力"各跑 3 次（每次 8 秒）。
set -u
R=/tmp/hm-tools/hm_relaunch.sh
run() {
  local L=$1; shift
  bash $R "$@" >/dev/null 2>&1
  perl -e 'select(undef,undef,undef,16)'
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -m 3 http://127.0.0.1:9333/json/version >/dev/null 2>&1 && break; perl -e 'select(undef,undef,undef,2)'; done
  for m in layers canvas layers canvas; do (cd /tmp/hm-tools && node hm_bench.mjs 8000 "$L" "$m" 2>&1 | tail -1); done
}
run B1-control
run B2-DISABLE_FAST_SYNC NATIVE_METAL_DISABLE_FAST_SYNC=1
run B3-control
run B4-DISABLE_FAST_SYNC NATIVE_METAL_DISABLE_FAST_SYNC=1
echo "压力对比跑完 $(date +%T)"

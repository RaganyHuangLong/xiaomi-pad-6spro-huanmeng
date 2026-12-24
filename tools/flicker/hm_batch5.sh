#!/bin/bash
# 第五批（屏幕没锁、对照与候选交替）：对照 → 强制拆开清/失效 → 对照 → 关 FastSync → 对照 → 关带作用域的事件通知 → 对照 → 关快速 CCU 屏障
set -u
R=/tmp/hm-tools/hm_run_cfg.sh
bash $R V1-control
bash $R V2-SPLIT_ALL_BARRIERS NATIVE_METAL_SPLIT_ALL_BARRIERS=1
bash $R V3-control
bash $R V4-DISABLE_FAST_SYNC NATIVE_METAL_DISABLE_FAST_SYNC=1
bash $R V5-control
bash $R V6-SCOPED_EVENT_SIGNAL NATIVE_METAL_DISABLE_SCOPED_EVENT_SIGNAL=1
bash $R V7-control
bash $R V8-FAST_CCU_BARRIER NATIVE_METAL_DISABLE_FAST_CCU_BARRIER=1
echo "第五批全部跑完 $(date +%T)"

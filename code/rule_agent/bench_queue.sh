#!/bin/bash
# 基准战队列（2026-12-23）：续跑旧计划 -> 冠军演进固定对照 -> 当前 main 补齐其余锚点
cd /root/rw/rule_agent || exit 1
PY=/usr/bin/python3
M=/root/rw/rule_agent/data/league/models

echo "[queue $(date +'%m-%d %H:%M:%S')] 阶段1 续跑 main(12230741)+v4d 计划"
$PY -u league_bench.py --candidate main=$M/models_league_candmain_12230741 --candidate v4d=/root/rw/rule_agent/models_v4d_docs_v1 --games-per-side 3 --game-ms 1200000 --rate 8 --workers 1

echo "[queue $(date +'%m-%d %H:%M:%S')] 阶段2 冠军演进对照 vs hist_knn (12230354/12230741/12230857/12230918)"
$PY -u league_bench.py --anchors hist_knn \
  --candidate c_12230354=$M/models_league_candmain_12230354 \
  --candidate main=$M/models_league_candmain_12230741 \
  --candidate main_12230857=$M/models_league_candmain_12230857 \
  --candidate main_12230918=$M/models_league_candmain_12230918 \
  --games-per-side 3 --game-ms 1200000 --rate 8 --workers 1

echo "[queue $(date +'%m-%d %H:%M:%S')] 阶段3 当前 main(@main) 对 hist_knn/hist_v3c/v4d 补齐（已跑过的自动跳过）"
$PY -u league_bench.py --candidate @main --anchors hist_knn,hist_v3c,v4d --games-per-side 3 --game-ms 1200000 --rate 8 --workers 1

echo "[queue $(date +'%m-%d %H:%M:%S')] 全部完成"

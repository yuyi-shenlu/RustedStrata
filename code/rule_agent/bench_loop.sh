#!/bin/bash
# 基准战循环：每轮解析当前 main（@main），与 hist_knn / hist_v3c / v4d 各打双边 3+3 局。
# 同一 main 的已完成场次由 league_bench 自动跳过（续跑去重）；main 换人后新一轮自动补跑。
cd /root/rw/rule_agent || exit 1
PY=/usr/bin/python3
echo "[loop $(date +'%m-%d %H:%M:%S')] 基准战循环启动"
while true; do
  echo "[loop $(date +'%m-%d %H:%M:%S')] 轮次开始：@main vs hist_knn,hist_v3c,v4d"
  $PY -u league_bench.py --candidate @main --anchors hist_knn,hist_v3c,v4d \
    --games-per-side 3 --game-ms 1200000 --rate 8 --workers 1
  echo "[loop $(date +'%m-%d %H:%M:%S')] 轮次结束，休眠 1200s"
  sleep 1200
done

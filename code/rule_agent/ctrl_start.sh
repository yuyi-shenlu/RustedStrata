#!/bin/bash
export HOME=/root
export LANG=C.UTF-8
cd /root/rw/rule_agent || exit 1
exec /usr/bin/python3 -u ctrl_v55.py --games-per-side 2 --rate 8 --game-ms 1200000 >> /root/rw/rule_agent/logs/ctrl_v55_out.log 2>&1

#!/bin/bash
export HOME=/root
export LANG=C.UTF-8
cd /root/rw/rule_agent || exit 1
for i in $(seq 1 150); do
  n=$(python3 -c "import json; rows=[json.loads(l) for l in open('/root/rw/rule_agent/data/league/pool_value.jsonl',encoding='utf-8',errors='ignore') if l.strip()]; print(len(set(str(r.get('group')) for r in rows)))")
  echo "[wait $(date +%H:%M:%S)] games=$n"
  if [ "$n" -ge 30 ]; then break; fi
  sleep 20
done
/usr/bin/python3 -u value_recheck.py --out data/league/value_recheck_g30.json >> logs/value_recheck_g30.log 2>&1
echo "[wait $(date +%H:%M:%S)] recheck done"

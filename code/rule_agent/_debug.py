import sys, json, glob
sys.path.insert(0,'/root/rw/handoff_20261130/repo_src/rw2')
from engine_bridge.replay.parser import parse_replay
rows=[json.loads(l) for l in open('/root/rw/rule_agent/data/replay_index_sample.jsonl')]
for i,r in enumerate(rows[:4]):
    print(i, r.get('ok'), r.get('map_name'), 'players', (r.get('players') or {}).get('player_count'),
          'teams', [(t.get('team_id'),t.get('names')) for t in (r.get('players') or {}).get('teams',[])],
          'errs', r.get('errors'), 'ev', r.get('winner_evidence'), 'path', r.get('path'))
p=rows[0]['path']
r=parse_replay(p)
print('chat n', len(r.get('chat',[])))
for ch in r.get('chat',[])[:12]:
    print(json.dumps(ch,ensure_ascii=False)[:300])

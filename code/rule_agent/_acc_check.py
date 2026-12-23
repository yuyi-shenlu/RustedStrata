# -*- coding: utf-8 -*-
import json, sys, random, collections
from pathlib import Path
ROOT = Path('/root/rw/rule_agent')
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'player'))
import rule_agent as RA
LEAGUE = ROOT / 'data' / 'league'
NEW = sorted([p for p in (LEAGUE / 'models').glob('candmain_*')], key=lambda p: p.stat().st_mtime)[-1]
rows = []
for l in open(LEAGUE / 'pool_main.jsonl', encoding='utf-8', errors='ignore'):
    if l.strip():
        try: rows.append(json.loads(l))
        except Exception: pass
samp = random.Random(1).sample(rows, 4000)
RA.MODEL_DIR = NEW
tr, _, _, _ = RA.load_models()
for task, key, labkey in (('intent', 'intent_tree', 'intent'),
                          ('produce', 'choice_produce_tree', 'choice'),
                          ('build', 'choice_build_tree', 'choice'),
                          ('upgrade', 'choice_upgrade_tree', 'choice')):
    t = tr.get(key); ok = n = 0
    for r in samp:
        if task != 'intent' and r.get('cmd') != task: continue
        y = r.get(labkey)
        if not y: continue
        pred = t.predict(r['x'])[0]
        ok += (pred == y); n += 1
    print('%-8s n=%4d acc=%.4f' % (task, n, ok / max(n, 1)))
print('NEW', NEW.name)

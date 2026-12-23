# -*- coding: utf-8 -*-
"""诊断：旧冠军(CART) vs 新候选(GBDT) 在同一批状态上的预测分布对比。"""
import json, sys, random, collections
from pathlib import Path

ROOT = Path('/root/rw/rule_agent')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'player'))
import rule_agent as RA

LEAGUE = ROOT / 'data' / 'league'
OLD = LEAGUE / 'models' / 'models_league_candmain_12230918'
NEWS = sorted([p for p in (LEAGUE / 'models').glob('candmain_*')], key=lambda p: p.stat().st_mtime)
NEW = NEWS[-1]

rows = []
for l in open(LEAGUE / 'pool_main.jsonl', encoding='utf-8', errors='ignore'):
    if not l.strip():
        continue
    try:
        r = json.loads(l)
    except Exception:
        continue
    if isinstance(r.get('x'), dict):
        rows.append(r)
rnd = random.Random(0)
samp = rnd.sample(rows, min(3000, len(rows)))
print('sample', len(samp), 'from pool', len(rows))
print('NEW', NEW.name)

def load(d):
    RA.MODEL_DIR = d
    tr, _, _, _ = RA.load_models()
    return tr

old = load(OLD)
new = load(NEW)
print('old keys', sorted(old.keys()), 'new keys', sorted(new.keys()))

def dist(tr, x, key):
    t = tr.get(key)
    if t is None:
        return None
    return t.predict_probs(x)

for task, key in (('intent', 'intent_tree'), ('produce', 'choice_produce_tree'),
                  ('build', 'choice_build_tree'), ('upgrade', 'choice_upgrade_tree'),
                  ('attack', 'attack_target_tree')):
    co, cn = collections.Counter(), collections.Counter()
    agree = tot = 0
    abs_new = 0
    p1s = []
    for r in samp:
        x = r['x']
        if task in ('produce', 'build', 'upgrade') and r.get('cmd') != task:
            continue
        if task == 'attack' and r.get('cmd') not in ('attack', 'attack_move', 'guard_attack'):
            continue
        po = dist(old, x, key)
        pn = dist(new, x, key)
        if not po or not pn:
            continue
        lo = po[0][0]; ln = pn[0][0]
        co[lo] += 1; cn[ln] += 1
        agree += 1 if lo == ln else 0
        tot += 1
        p1s.append(pn[0][1])
        if getattr(new[key], 'calibrated', False) and pn[0][1] < 0.30:
            abs_new += 1
    print('==', task, 'n', tot, 'agree %.3f' % (agree / max(tot, 1)), 'new_abstain_rate %.3f' % (abs_new / max(tot, 1)))
    print('   old top:', co.most_common(6))
    print('   new top:', cn.most_common(6))
    if p1s:
        print('   new top1 prob: min %.2f p25 %.2f med %.2f p75 %.2f max %.2f' % (
            min(p1s), sorted(p1s)[len(p1s)//4], sorted(p1s)[len(p1s)//2], sorted(p1s)[3*len(p1s)//4], max(p1s)))

# -*- coding: utf-8 -*-
"""从 melee_race_player_20min.json 生成机器可读的「人类单人逐分钟命令基线标准」JSON。
标准带：
  - 命令条数/分钟：核心带 P25~P75，合格带 P10~P90，参考中位数/均值
  - 动作类型：单人平均次数/分钟 + 占比(%)，按分钟给出
"""
import json, statistics as st, os, collections

WD = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(WD, 'melee_race_player_20min.json'), encoding='utf-8'))
TYPES = ['move', 'build', 'produce', 'upgrade', 'repair', 'attack', 'unknown',
         'loadInto', 'attackMove', 'reclaim', 'patrol', 'loadUp', 'guard']
MAIN = ['move', 'build', 'produce', 'upgrade', 'repair', 'attack']


def pct(xs, q):
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    f = int(k); c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


vals = {m: [] for m in range(1, 21)}
types = {m: collections.Counter() for m in range(1, 21)}
games = {m: 0 for m in range(1, 21)}
for g in d['games']:
    for m in range(1, 21):
        act = 0
        for tr in g['teams']:
            mm = tr['minutes'][m - 1]
            t = mm['total']
            if t > 0:
                act += 1
                vals[m].append(t)
                for k, v in mm['by_type'].items():
                    types[m][k] += v
        if act > 0:
            games[m] += 1

out = {
    'standard_id': 'STD-MELEE-SINGLE-PLAYER-20MIN',
    'version': '1.0',
    'date': '2026-12-18',
    'source': '/root/rw/reply/replay/race/*.replay (29 complete games, dedup; 27 played past 20 min)',
    'unit': 'single player (= one team id in FFA), per minute from game start, frames/30fps, 1min=1800 frames',
    'population': 'active players only (>=1 command in that minute)',
    'minutes': {},
}
for m in range(1, 21):
    xs = vals[m]
    tot = sum(types[m].values())
    n = len(xs)
    rec = {
        'minute': m,
        'n_games_with_commands': games[m],
        'n_active_players': n,
        'commands': {
            'mean': round(sum(xs) / n, 2), 'median': st.median(xs),
            'p10': round(pct(xs, .10), 1), 'p25': round(pct(xs, .25), 1),
            'p75': round(pct(xs, .75), 1), 'p90': round(pct(xs, .90), 1),
            'min': min(xs), 'max': max(xs),
            'target_band': [round(pct(xs, .25), 1), round(pct(xs, .75), 1)],
            'pass_band': [round(pct(xs, .10), 1), round(pct(xs, .90), 1)],
        },
        'per_player': {}, 'share_pct': {},
    }
    for t in TYPES:
        v = types[m].get(t, 0)
        if v == 0:
            continue
        rec['per_player'][t] = round(v / n, 2)
        rec['share_pct'][t] = round(100.0 * v / tot, 1)
    rec['share_pct']['_other'] = round(100.0 * (tot - sum(types[m].get(t, 0) for t in MAIN)) / tot, 1)
    out['minutes'][str(m)] = rec

outp = os.path.join(WD, 'baseline_melee_single_player_20min.json')
json.dump(out, open(outp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('WROTE', outp)
for m in range(1, 21):
    r = out['minutes'][str(m)]
    c = r['share_pct']
    print(m, r['commands']['median'], r['commands']['target_band'], r['commands']['mean'],
          'move', c.get('move'), 'build', c.get('build'), 'produce', c.get('produce'),
          'upg', c.get('upgrade'), 'rep', c.get('repair'), 'atk', c.get('attack'), 'oth', c.get('_other'))

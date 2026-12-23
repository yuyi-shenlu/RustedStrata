# -*- coding: utf-8 -*-
"""值头（value_head）信号复核：pool_value.jsonl 的局数增长后，用留一局交叉验证 + 多种子 group_split 复核 AUC。
用法: python3 value_recheck.py [--out data/league/value_recheck.json]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, '/root/rw/rule_agent')
import league_ml
import train_trees_v3 as tt

LEAGUE = Path('/root/rw/rule_agent/data/league')


def _fit(rows, names):
    lgb = league_ml._lgb()
    P = dict(league_ml.DEFAULT_PARAMS)
    P.update({'objective': 'binary', 'num_threads': 4, 'verbose': -1,
              'boost_from_average': False, 'force_col_wise': True,
              'num_leaves': min(P['num_leaves'], max(7, len(rows) // 20))})
    X = league_ml._matrix(rows, names)
    y = np.asarray([int(r['y']) for r in rows], dtype=np.int32)
    w = np.asarray([float(r.get('w', 1.0)) for r in rows], dtype=np.float64)
    b = lgb.train(P, lgb.Dataset(X, label=y, weight=w, free_raw_data=True), num_boost_round=P['n_rounds'])
    return b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(LEAGUE / 'value_recheck.json'))
    ap.add_argument('--min-games', type=int, default=1)
    args = ap.parse_args()
    names = list(tt.FEATURE_NAMES)
    rows = []
    for l in (LEAGUE / 'pool_value.jsonl').read_text(encoding='utf-8', errors='ignore').splitlines():
        try:
            r = json.loads(l)
        except Exception:
            continue
        if isinstance(r.get('x'), dict) and r.get('y') in (0, 1):
            rows.append(r)
    groups = {}
    for r in rows:
        groups.setdefault(str(r.get('group')), []).append(r)
    n_games = len(groups)
    res = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'n_rows': len(rows), 'n_games': n_games,
           'games': {k: {'n': len(v), 'pos': sum(int(x['y']) for x in v)} for k, v in sorted(groups.items())}}
    print('[recheck] rows=%d games=%d' % (len(rows), n_games), flush=True)
    if n_games < args.min_games or n_games < 3:
        res['note'] = 'not enough games'
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
        return
    # 1) 留一局交叉验证（防泄漏：验证集整局来自训练时未见过的对局）
    loo = {}
    aucs = []
    for g, va in sorted(groups.items()):
        tr = [r for k, v in groups.items() if k != g for r in v]
        if len(tr) < 60 or len(set(int(r['y']) for r in tr)) < 2 or len(set(int(r['y']) for r in va)) < 2:
            continue
        b = _fit(tr, names)
        p = b.predict(league_ml._matrix(va, names), raw_score=True).reshape(-1)
        y = np.asarray([int(r['y']) for r in va], dtype=np.int32)
        a = league_ml._auc(y, p)
        if a is None:
            continue
        acc = float(((p >= 0).astype(int) == y).mean())
        loo[g] = {'n_val': len(va), 'auc': round(a, 4), 'acc_raw05': round(acc, 4)}
        aucs.append(a)
        print('  LOO %-22s n=%3d auc=%.3f acc=%.3f' % (g, len(va), a, acc), flush=True)
    res['loo'] = loo
    if aucs:
        res['loo_mean_auc'] = round(float(np.mean(aucs)), 4)
        res['loo_median_auc'] = round(float(np.median(aucs)), 4)
        res['loo_min_auc'] = round(float(np.min(aucs)), 4)
        res['loo_max_auc'] = round(float(np.max(aucs)), 4)

    # 2) 现行 group_split 协议（val_frac=0.15）多种子：报告验证 AUC 的方差与均值
    seeds = []
    for seed in range(1, 11):
        tr_i, va_i = league_ml.group_split(rows, 0.15, seed, 4032)
        if not tr_i or not va_i:
            continue
        tr = [rows[i] for i in tr_i]
        va = [rows[i] for i in va_i]
        if len(set(int(r['y']) for r in tr)) < 2 or len(set(int(r['y']) for r in va)) < 2:
            continue
        b = _fit(tr, names)
        p = b.predict(league_ml._matrix(va, names), raw_score=True).reshape(-1)
        y = np.asarray([int(r['y']) for r in va], dtype=np.int32)
        a = league_ml._auc(y, p)
        if a is None:
            continue
        seeds.append({'seed': seed, 'n_val': len(va), 'n_val_groups': len(set(rows[i].get('group') for i in va_i)),
                      'auc': round(a, 4)})
    res['group_split_seeds'] = seeds
    if seeds:
        res['gs_auc_mean'] = round(float(np.mean([s['auc'] for s in seeds])), 4)
        res['gs_auc_min'] = round(float(np.min([s['auc'] for s in seeds])), 4)
        res['gs_auc_max'] = round(float(np.max([s['auc'] for s in seeds])), 4)
    print('[recheck] LOO mean=%.4f median=%.4f (min %.3f max %.3f); group_split 10 seeds mean=%.4f range %.3f~%.3f' % (
        res.get('loo_mean_auc', 0), res.get('loo_median_auc', 0), res.get('loo_min_auc', 0), res.get('loo_max_auc', 0),
        res.get('gs_auc_mean', 0), res.get('gs_auc_min', 0), res.get('gs_auc_max', 0)), flush=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()

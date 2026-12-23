# -*- coding: utf-8 -*-
"""受控对照：用与 GBDT 挑战者（candmain_12231041 同一 pool_main 时点）相同池训练 CART 引擎模型，
作为“旧管线 vs 新管线”的对照候选人。输出到 data/league/models/ctrl_cart_20261223。"""
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, '/root/rw/rule_agent')
import league_train as LT


class A:
    engine = 'cart'
    value_head = 0


def main():
    base = Path('/root/rw/rule_agent/data/league/models/models_league_candmain_12230918')
    out = Path('/root/rw/rule_agent/data/league/models/ctrl_cart_20261223')
    rows = LT.load_pool('pool_main')
    # 快照当前 pool_main 的统计，便于报告对照
    n_w1 = sum(1 for r in rows if float(r.get('w', 1.0)) >= 0.99)
    t0 = time.time()
    m = LT.train_model(rows, base, out, value_rows=None, args=A())
    m['pool_snapshot'] = {'rows': len(rows), 'w_ge_0_99': n_w1, 'ts': time.strftime('%Y-%m-%d %H:%M:%S')}
    (out / 'ctrl_metrics.json').write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding='utf-8')
    print('[cart_ctrl] rows=%d w>=0.99=%d sec=%.1f' % (len(rows), n_w1, time.time() - t0))
    for k, v in (m.get('tasks') or {}).items():
        print('  ', k, v)


if __name__ == '__main__':
    main()

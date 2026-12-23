# -*- coding: utf-8 -*-
"""第五十五轮验证：GBDT 引擎 / 弃权门控 的真实对局受控对照（2026-12-23）。

对手固定为当前联赛 main（models_league_candmain_12230918），候选为 GBDT 全池挑战者 candmain_12231041。
三个条件（每条件对 main 双边各 2 局，P0/P1 各 2）：
  gbdt_abstain1 : 默认（RULE_ABSTAIN=1，gbdt 意图/选择器弃权生效）
  gbdt_abstain0 : RULE_ABSTAIN=0（关掉弃权门控，只考模型本身）
  cart_ctrl     : 同池同权重范围（w>=0.99）新训 CART 引擎模型（旧管线对照）
结果写 data/league/ctrl_v55_20261223.jsonl（可按 condition/side/game 续跑去重），日志 logs/ctrl_v55.log。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path('/root/rw/rule_agent')
PLAYER = ROOT / 'player'
RUNNER = PLAYER / 'run_rule_match.py'
LEAGUE = ROOT / 'data' / 'league'
OUT_ROOT = Path('/root/rw/b11_live/run_rule/ctrl')
LOG = ROOT / 'logs' / 'ctrl_v55.log'
RESULT = LEAGUE / 'ctrl_v55_20261223.jsonl'
MAIN_DIR = '/root/rw/rule_agent/data/league/models/models_league_candmain_12230918'
GBDT_DIR = '/root/rw/rule_agent/data/league/models/candmain_12231041'
CART_DIR = '/root/rw/rule_agent/data/league/models/ctrl_cart_20261223'

CONDITIONS = [
    ('gbdt_abstain1', GBDT_DIR, {}),
    ('gbdt_abstain0', GBDT_DIR, {'RULE_ABSTAIN': '0'}),
    ('cart_ctrl', CART_DIR, {}),
]


def log(msg):
    line = '[ctrl %s] %s' % (time.strftime('%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def read_points(out: Path):
    for rel in ('host/internal.json', 'join/internal.json'):
        ip = out / rel
        if not ip.is_file():
            continue
        try:
            d = json.loads(ip.read_text(encoding='utf-8'))
            units = ((d.get('finalWitness') or {}).get('units') or [])
            cnt = {0: 0, 1: 0}
            for u in units:
                if u.get('dead'):
                    continue
                pl = u.get('player')
                if pl in (0, 1):
                    cnt[pl] += 1
            return [cnt[0], cnt[1]]
        except Exception:
            continue
    return None


def load_done():
    done = set()
    if RESULT.is_file():
        for l in RESULT.read_text(encoding='utf-8', errors='ignore').splitlines():
            try:
                r = json.loads(l)
                done.add((r.get('condition'), r.get('candidate_side'), int(r.get('game', -1))))
            except Exception:
                continue
    return done


def one_match(args, cond, cand_dir, env_ovr, side, game):
    out = OUT_ROOT / ('%s_s%d_g%d_%d' % (cond, side, game, os.getpid()))
    shutil.rmtree(out, ignore_errors=True)  # 运行器要求 out_dir 不存在，由它自己创建
    dir_a, dir_b = (cand_dir, MAIN_DIR) if side == 0 else (MAIN_DIR, cand_dir)
    wall = int(args.game_ms / 1000.0 / max(args.rate, 0.1)) + 90
    cmd = [sys.executable, str(RUNNER), '--out-dir', str(out), '--port', str(args.port),
           '--display', ':' + str(args.display), '--game-ms', str(args.game_ms), '--wall', str(wall),
           '--rate', str(args.rate), '--model0', dir_a, '--model1', dir_b]
    env = dict(os.environ)
    env.update(env_ovr)
    t0 = time.time()
    rc = 1
    err = ''
    try:
        r = subprocess.run(cmd, cwd=str(PLAYER), capture_output=True, text=True, timeout=wall + 180, env=env)
        rc = r.returncode
        if rc != 0:
            err = ((r.stderr or '') + '\n' + (r.stdout or ''))[-400:]
    except Exception as e:
        log('match exception %s: %r' % (cond, e))
        err = repr(e)
    winner = natural = None
    sp = out / 'match_summary.json'
    if sp.is_file():
        try:
            d = json.loads(sp.read_text(encoding='utf-8'))
            natural = (d.get('host') or {}).get('naturalResult')
            if natural == 'LOCAL_NATIVE_VICTORY':
                winner = 'a'
            elif natural == 'LOCAL_NATIVE_DEFEAT':
                winner = 'b'
        except Exception:
            pass
    points = None
    if winner is None and natural == 'ONGOING':
        points = read_points(out)
        if points and abs(points[0] - points[1]) >= 1:
            winner = 'a' if points[0] > points[1] else 'b'
    cand_won = None
    if winner == 'a':
        cand_won = (side == 0)
    elif winner == 'b':
        cand_won = (side == 1)
    rec = {
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'condition': cond, 'candidate_side': 'a(P0)' if side == 0 else 'b(P1)',
        'game': game, 'winner': winner, 'candidate_won': cand_won, 'natural': natural, 'points': points,
        'sec': round(time.time() - t0, 1), 'game_ms': args.game_ms, 'rate': args.rate, 'rc': rc,
        'env': env_ovr, 'err': err,
    }
    with open(RESULT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    log('%s [%s] g%d -> winner=%s cand_won=%s natural=%s points=%s %.1fs rc=%d %s' % (
        cond, rec['candidate_side'], game, winner, cand_won, natural, points, rec['sec'], rc,
        ('ERR=' + err.replace('\n', ' | ')) if err else ''))
    shutil.rmtree(out, ignore_errors=True)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games-per-side', type=int, default=2)
    ap.add_argument('--game-ms', type=int, default=1200000)
    ap.add_argument('--rate', type=float, default=8.0)
    ap.add_argument('--port', type=int, default=5400)
    ap.add_argument('--display', type=int, default=140)
    ap.add_argument('--conditions', default='gbdt_abstain1,gbdt_abstain0,cart_ctrl')
    args = ap.parse_args()
    for d in (LEAGUE, OUT_ROOT):
        d.mkdir(parents=True, exist_ok=True)
    done = load_done()
    want = [c.strip() for c in args.conditions.split(',') if c.strip()]
    summary = []
    for cond, cdir, env_ovr in CONDITIONS:
        if cond not in want:
            continue
        if not Path(cdir).is_dir():
            log('SKIP %s: 候选目录不存在 %s' % (cond, cdir))
            continue
        wins = losses = draws = 0
        for side in (0, 1):
            for game in range(1, args.games_per_side + 1):
                if (cond, 'a(P0)' if side == 0 else 'b(P1)', game) in done:
                    log('skip done %s side=%d g%d' % (cond, side, game))
                    continue
                rec = one_match(args, cond, cdir, env_ovr, side, game)
                if rec['candidate_won'] is True:
                    wins += 1
                elif rec['candidate_won'] is False:
                    losses += 1
                else:
                    draws += 1
        summary.append({'condition': cond, 'w': wins, 'l': losses, 'd': draws})
        log('== %s 本次 %d 胜 %d 负 %d 平' % (cond, wins, losses, draws))
    # 全文件按 (condition, side, game) 去重汇总
    seen = {}
    if RESULT.is_file():
        for l in RESULT.read_text(encoding='utf-8', errors='ignore').splitlines():
            try:
                r = json.loads(l)
                seen[(r.get('condition'), r.get('candidate_side'), r.get('game'))] = r
            except Exception:
                continue
    agg = {}
    for k, r in seen.items():
        d = agg.setdefault(r['condition'], {'w': 0, 'l': 0, 'd': 0, 'n': 0, 'segs': []})
        d['n'] += 1
        d['segs'].append(r.get('sec'))
        if r.get('candidate_won') is True:
            d['w'] += 1
        elif r.get('candidate_won') is False:
            d['l'] += 1
        else:
            d['d'] += 1
    log('===== 汇总（去重后全量） =====')
    for k, d in sorted(agg.items()):
        log('%s: %d 胜 %d 负 %d 平 (n=%d)' % (k, d['w'], d['l'], d['d'], d['n']))
    (LEAGUE / 'ctrl_v55_summary.json').write_text(
        json.dumps({'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'agg': agg}, ensure_ascii=False, indent=1),
        encoding='utf-8')


if __name__ == '__main__':
    main()

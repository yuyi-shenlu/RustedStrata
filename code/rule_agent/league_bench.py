# -*- coding: utf-8 -*-
"""固定基准战（2026-12-23 测量修正；v2 增补续跑去重）：
同一对模型、同一地图、同一参数下，双边各 games_per_side 局（P0/P1 各半），20 分钟满局或自然分胜负。
v2:
  - 续跑：按 (candidate, anchor, candidate_side) 统计已有有效场次，重启只补跑缺的局，不重复跑；
  - 支持 --candidate @main：自动解析 members.json 中当前 main，名字固定为 main_<时间戳后缀>；
  - 汇总按全文件去重（每组每侧只认前 games_per_side 条有效记录），并报告去重后真实完成度。
用法:
  python3 league_bench.py --candidate main=/path/to/model --games-per-side 3 --game-ms 1200000 --rate 8
  python3 league_bench.py --candidate @main --anchors hist_knn,hist_v3c,v4d ...
结果: data/league/benchmark.jsonl + logs/bench.log
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path('/root/rw/rule_agent')
PLAYER = ROOT / 'player'
RUNNER = PLAYER / 'run_rule_match.py'
LEAGUE = ROOT / 'data' / 'league'
BENCH_JSONL = LEAGUE / 'benchmark.jsonl'
OUT_ROOT = Path('/root/rw/b11_live/run_rule/bench')
LOG = ROOT / 'logs' / 'bench.log'

ANCHORS = {
    'hist_knn': '/root/rw/rule_agent/data/league/models/hist_knn',
    'hist_v3c': '/root/rw/rule_agent/data/league/models/hist_v3c',
    'v4d': '/root/rw/rule_agent/models_v4d_docs_v1',
}


def log(msg):
    line = '[bench %s] %s' % (time.strftime('%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def read_points(out: Path):
    """终局双方存活矿（extractor*）数（0 vs 1）——2026-12-23 起对局胜负以占矿数量为标准。"""
    for rel in ('host/internal.json', 'join/internal.json'):
        ip = out / rel
        if not ip.is_file():
            continue
        try:
            d = json.loads(ip.read_text(encoding='utf-8'))
            units = ((d.get('finalWitness') or {}).get('units') or [])
            if not units:
                continue
            cnt = {0: 0, 1: 0}
            for u in units:
                if u.get('dead'):
                    continue
                t = str(u.get('type', '')).lower()
                if 'extractor' not in t:
                    continue
                try:
                    b = u.get('built')
                    if b is not None and float(b) < 0.99:
                        continue
                except Exception:
                    pass
                pl = u.get('player')
                if pl in (0, 1):
                    cnt[pl] += 1
            return [cnt[0], cnt[1]]
        except Exception:
            continue
    return None


def resolve_main():
    """从 members.json 读当前 main，返回 (name, dir)。名字固定为 main_<dir 末尾后缀>。"""
    d = json.loads((LEAGUE / 'members.json').read_text(encoding='utf-8'))
    cur = [m for m in d.get('members', []) if m.get('kind') == 'main']
    if not cur:
        raise SystemExit('members.json 中没有 kind=main 的成员')
    m = cur[-1]
    suffix = m['dir'].rstrip('/').rsplit('_', 1)[-1]
    return 'main_' + suffix, m['dir']


def load_rows():
    rows = []
    if BENCH_JSONL.is_file():
        for line in BENCH_JSONL.read_text(encoding='utf-8', errors='replace').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def valid_row(r):
    """有效场次：rc==0 且至少知道结局（natural 非空）。"""
    return r.get('rc') == 0 and r.get('natural') is not None


def dedupe(rows, games_per_side):
    """按 (candidate, anchor, side) 保留每组每侧前 games_per_side 条有效记录。
    返回 (unique_rows, duplicate_count, invalid_count)。"""
    seen = {}
    uniq, dup, invalid = [], 0, 0
    for r in rows:
        if not valid_row(r):
            invalid += 1
            continue
        k = (r.get('candidate'), r.get('anchor'), r.get('candidate_side'))
        n = seen.get(k, 0)
        if n >= games_per_side:
            dup += 1
            continue
        seen[k] = n + 1
        uniq.append(r)
    return uniq, dup, invalid


def one_match(args, cand_name, cand_dir, anchor_name, anchor_dir, side, seq, slot):
    """side=0: 候选当 a(P0)；side=1: 候选当 b(P1)。seq 为该侧第几局（1..games_per_side）。"""
    tag = '%s_vs_%s_s%d_g%d_%d' % (cand_name, anchor_name, side, seq, os.getpid())
    out = OUT_ROOT / tag
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    dir_a, dir_b = (cand_dir, anchor_dir) if side == 0 else (anchor_dir, cand_dir)
    port = args.port_base + slot
    disp = ':%d' % (args.display_base + slot)
    wall = int(args.game_ms / 1000.0 / max(args.rate, 0.1)) + 90
    cmd = [sys.executable, str(RUNNER), '--out-dir', str(out), '--port', str(port),
           '--display', disp, '--game-ms', str(args.game_ms), '--wall', str(wall),
           '--rate', str(args.rate), '--model0', dir_a, '--model1', dir_b]
    t0 = time.time()
    rc = 1
    try:
        r = subprocess.run(cmd, cwd=str(PLAYER), capture_output=True, text=True, timeout=wall + 180)
        rc = r.returncode
    except Exception as e:
        log('match exception %s: %r' % (tag, e))
    winner = natural = None
    sp = out / 'match_summary.json'
    if sp.is_file():
        try:
            d = json.loads(sp.read_text(encoding='utf-8'))
            natural = (d.get('host') or {}).get('naturalResult')
        except Exception:
            pass
    # 2026-12-23 起：胜负统一以终局占矿数量为标准（矿多者胜；矿数相等算平；
    # 只有拿不到终局 witness 时才退回自然胜负）
    mine_pair = read_points(out)
    points = mine_pair
    if mine_pair is not None:
        if mine_pair[0] > mine_pair[1]:
            winner = 'a'
        elif mine_pair[1] > mine_pair[0]:
            winner = 'b'
    elif natural == 'LOCAL_NATIVE_VICTORY':
        winner = 'a'
    elif natural == 'LOCAL_NATIVE_DEFEAT':
        winner = 'b'
    cand_won = None
    if winner == 'a':
        cand_won = (side == 0)
    elif winner == 'b':
        cand_won = (side == 1)
    rec = {
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'candidate': cand_name, 'anchor': anchor_name,
        'candidate_side': 'a(P0)' if side == 0 else 'b(P1)', 'seq': seq,
        'candidate_dir': cand_dir, 'anchor_dir': anchor_dir,
        'winner': winner, 'candidate_won': cand_won, 'natural': natural, 'points': points,
        'mines': mine_pair, 'standard': 'mines',
        'sec': round(time.time() - t0, 1), 'game_ms': args.game_ms, 'rate': args.rate,
        'rc': rc,
    }
    with open(BENCH_JSONL, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    log('%s vs %s [%s g%d] -> winner=%s cand_won=%s natural=%s points=%s %.1fs' % (
        cand_name, anchor_name, rec['candidate_side'], seq, winner, cand_won, natural, points, rec['sec']))
    shutil.rmtree(out, ignore_errors=True)
    return rec


def write_summary(games_per_side):
    rows = load_rows()
    uniq, dup, invalid = dedupe(rows, games_per_side)
    by = {}
    for r in uniq:
        k = (r['candidate'], r['anchor'])
        d = by.setdefault(k, {'w': 0, 'l': 0, 'd': 0, 'side': {'a(P0)': [0, 0, 0], 'b(P1)': [0, 0, 0]}})
        si = {'a(P0)': 0, 'b(P1)': 1}[r['candidate_side']]
        if r['candidate_won'] is True:
            d['w'] += 1
            d['side'][r['candidate_side']][0] += 1
        elif r['candidate_won'] is False:
            d['l'] += 1
            d['side'][r['candidate_side']][1] += 1
        else:
            d['d'] += 1
            d['side'][r['candidate_side']][2] += 1
    summary = []
    for (c, a), d in sorted(by.items()):
        g = d['w'] + d['l']
        done = sum(1 for r in uniq if r['candidate'] == c and r['anchor'] == a)
        row = {'candidate': c, 'anchor': a, 'w': d['w'], 'l': d['l'], 'd': d['d'],
               'winrate': round(d['w'] / g, 3) if g else None, 'by_side': d['side'],
               'games_done': done, 'games_plan': 2 * games_per_side}
        summary.append(row)
        log('%-14s vs %-8s %d胜%d负%d平 胜率=%s 分槽位=%s 完成=%d/%d' % (
            c, a, d['w'], d['l'], d['d'], ('%.0f%%' % (100 * d['w'] / g)) if g else 'NA',
            d['side'], done, 2 * games_per_side))
    out = LEAGUE / ('benchmark_summary_%s.json' % time.strftime('%m%d%H%M%S'))
    payload = {'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'games_per_side': games_per_side,
               'unique_games': len(uniq), 'duplicates_dropped': dup, 'invalid_dropped': invalid,
               'rows': summary}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    log('汇总：有效唯一场次 %d（丢弃重复 %d 条、无效 %d 条） -> %s' % (len(uniq), dup, invalid, out))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--candidate', action='append', required=True, help='name=dir 或 @main')
    ap.add_argument('--anchors', default='hist_knn,hist_v3c,v4d')
    ap.add_argument('--games-per-side', type=int, default=3)
    ap.add_argument('--game-ms', type=int, default=1200000)
    ap.add_argument('--rate', type=float, default=8.0)
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--port-base', type=int, default=5340)
    ap.add_argument('--display-base', type=int, default=130)
    ap.add_argument('--no-resume', action='store_true', help='忽略已有记录从头跑（默认续跑）')
    args = ap.parse_args()
    for d in (LEAGUE, OUT_ROOT):
        d.mkdir(parents=True, exist_ok=True)
    cands = []
    for c in args.candidate:
        if c.strip() in ('@main', 'current_main', '@current_main'):
            name, d = resolve_main()
            log('解析当前 main -> %s (%s)' % (name, d))
        else:
            name, d = c.split('=', 1)
            if d.strip() == '@main':
                d = resolve_main()[1]
        if not (Path(d) / 'intent_tree.pkl').is_file() and not Path(d).is_dir():
            log('WARN 候选目录不存在或为空，跳过 %s=%s' % (name, d))
            continue
        cands.append((name, d))
    anchors = []
    for a in args.anchors.split(','):
        a = a.strip()
        if a in ANCHORS and Path(ANCHORS[a]).is_dir():
            anchors.append((a, ANCHORS[a]))

    existing = [] if args.no_resume else load_rows()
    done_count = {}
    for r in existing:
        if valid_row(r):
            k = (r.get('candidate'), r.get('anchor'), r.get('candidate_side'))
            done_count[k] = done_count.get(k, 0) + 1

    jobs, skipped = [], 0
    for cname, cdir in cands:
        for aname, adir in anchors:
            if os.path.realpath(cdir) == os.path.realpath(adir):
                continue
            for side in (0, 1):
                slabel = 'a(P0)' if side == 0 else 'b(P1)'
                done = done_count.get((cname, aname, slabel), 0)
                for seq in range(1, args.games_per_side + 1):
                    if seq <= done:
                        skipped += 1
                        continue
                    jobs.append((cname, cdir, aname, adir, side, seq))
    log('bench start(%s) cands=%s anchors=%s games/side=%d game_ms=%d rate=%s workers=%d 待跑=%d 已有跳过=%d' % (
        'no-resume' if args.no_resume else 'resume', [c[0] for c in cands], [a[0] for a in anchors],
        args.games_per_side, args.game_ms, args.rate, args.workers, len(jobs), skipped))
    results = []
    lock = __import__('threading').Lock()

    def run(job, slot):
        cname, cdir, aname, adir, side, seq = job
        rec = one_match(args, cname, cdir, aname, adir, side, seq, slot)
        with lock:
            results.append(rec)
        return rec

    from queue import Queue
    slots = Queue()
    for s in range(args.workers):
        slots.put(s)

    def worker(job):
        s = slots.get()
        try:
            return run(job, s)
        finally:
            slots.put(s)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(worker, jobs))

    log('===== 汇总（固定基准战，全文件去重） =====')
    write_summary(args.games_per_side)


if __name__ == '__main__':
    main()

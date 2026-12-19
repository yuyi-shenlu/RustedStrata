"""Small command entry point; all operations remain local and explicit."""
import argparse
import json
import os
import subprocess
import sys
import uuid
from b09_common import ROOT, atomic, local, safe_name


def main():
    p = argparse.ArgumentParser(description='PC1.15 local experiment platform')
    p.add_argument('command', choices=['register', 'versions', 'version-verify', 'create', 'run', 'status', 'results',
                   'stop', 'clear-stop', 'experiment-verify', 'compare', 'analyze', 'optimize', 'terrain', 'capabilities', 'combat', 'verify'])
    a, rest = p.parse_known_args()
    if a.command == 'create':
        q = argparse.ArgumentParser()
        q.add_argument('--id', required=True)
        q.add_argument('--dir', required=True)
        q.add_argument('--candidate', required=True)
        q.add_argument('--baseline', required=True)
        q.add_argument('--pairs', type=int, default=2)
        q.add_argument('--cpu-percent', type=float, default=25)
        q.add_argument('--memory-mb', type=int, default=4096)
        q.add_argument('--disk-mb', type=int, default=12288)
        q.add_argument('--game-ms', type=int, default=2400000)
        q.add_argument('--wall-seconds', type=int, default=240)
        q.add_argument('--outer-rate', type=float, default=32)
        b = q.parse_args(rest)
        from c03_registry import entrant
        from c02_experiment import create
        config = {'id': safe_name(b.id), 'pairs': b.pairs, 'outerRate': b.outer_rate,
                  'entrants': [entrant(b.candidate, 'candidate'), entrant(b.baseline, 'baseline')],
                  'budget': {'maxConcurrentMatches': 1, 'maxGames': 2*b.pairs, 'cpuPercent': b.cpu_percent,
                             'memoryMB': b.memory_mb, 'diskMB': b.disk_mb, 'gameMs': b.game_ms, 'wallSeconds': b.wall_seconds}}
        cfg = ROOT / 'tmp/c-launcher' / (b.id + '-' + uuid.uuid4().hex + '.json')
        atomic(cfg, config)
        state = create(b.dir, cfg)
        print(json.dumps({'created': str(local(b.dir)), 'games': len(state['games'])}))
        return
    if a.command == 'run' and '--background' in rest:
        q = argparse.ArgumentParser()
        q.add_argument('--dir', required=True)
        q.add_argument('--background', action='store_true')
        q.add_argument('--max-games', type=int)
        b = q.parse_args(rest)
        folder = local(b.dir)
        if not (folder / 'experiment.json').exists():
            raise ValueError('experiment_missing')
        output = folder / ('background-' + uuid.uuid4().hex[:8] + '.log')
        args = ['run', '--dir', str(folder)]
        if b.max_games is not None:
            args += ['--max-games', str(b.max_games)]
        with output.open('xb') as log:
            proc = subprocess.Popen([sys.executable, str(ROOT / 'scripts/c02_experiment.py'), *args], cwd=ROOT,
                    stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
        print(json.dumps({'backgroundManagerPid': proc.pid, 'log': output.relative_to(ROOT).as_posix()}))
        return
    if a.command in ['register', 'versions', 'version-verify']:
        module, args = 'c03_registry.py', [{'register': 'register', 'versions': 'list', 'version-verify': 'verify'}[a.command], *rest]
    elif a.command in ['run', 'status', 'results', 'stop', 'clear-stop', 'experiment-verify']:
        module, args = 'c02_experiment.py', [{'results': 'status', 'experiment-verify': 'verify'}.get(a.command, a.command), *rest]
    elif a.command in ['terrain', 'capabilities', 'combat']:
        module, args = 'c04_evidence.py', [a.command, *rest]
    else:
        module = {'compare': 'c03_regression.py', 'analyze': 'c01_postmatch.py', 'optimize': 'c05_optimize.py', 'verify': 'c06_verify.py'}[a.command]
        args = rest
    raise SystemExit(subprocess.call([sys.executable, str(ROOT / 'scripts' / module), *args], cwd=ROOT))


if __name__ == '__main__':
    main()

"""One budgeted original attempt; B09 execution and replay/referee remain authoritative."""
import argparse
import os
import threading
import time
from b09_common import ROOT, GAME, JAR_SHA, atomic, load, sha
from pathlib import Path
from c02_resources import apply_limits


def owned_paths(spec, folder):
    rid = spec['runId']
    return [folder, ROOT / 'runtime/b09' / rid, ROOT / 'tmp/b09' / rid, ROOT / 'build/b09' / rid,
            *list((ROOT / 'runtime/b08').glob('replay-' + rid + '-*')),
            *list((ROOT / 'build/b08').glob('replay-' + rid + '-*'))]


def disk_bytes(specs, folder):
    paths = {p for spec in specs for p in owned_paths(spec, folder)}
    total = 0
    for path in paths:
        if path.exists():
            for p in path.rglob('*'):
                try:
                    if p.is_file():
                        total += p.stat().st_size
                except FileNotFoundError:
                    pass
    return total


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--spec', required=True)
    p.add_argument('--experiment', required=True)
    a = p.parse_args()
    folder = ROOT / a.experiment
    spec = load(a.spec)
    budget = spec['experimentBudget']
    measured = apply_limits(budget['cpuPercent'], budget['memoryMB'])
    os.environ['JAVA_TOOL_OPTIONS'] = '-Xmx512m -XX:ActiveProcessorCount=2'
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    os.environ['PYTHONNOUSERSITE'] = '1'
    os.environ.pop('PYTHONPATH', None)
    os.environ.pop('PYTHONHOME', None)
    from b09_game import run
    from b09_referee import finish, seal
    from b11_terminal_evaluate import build_bundle, evaluate
    done = threading.Event()
    breaches = []
    specs = [load(path) for path in sorted((folder / 'specs').glob('*.json'))]
    stop_path = folder / 'stop.request'
    def versions_valid():
        from c03_registry import validate
        for e in spec['entrants'].values():
            if e.get('registeredVersion'):
                path = ROOT / e['registeredVersion']
                validate(path)
                if sha(path / 'version.json') != e['versionSHA256']:
                    raise ValueError('registered_version_changed_during_game')
    versions_valid()
    identity_ok = False
    def watch():
        while not done.wait(1):
            usage = disk_bytes(specs, folder)
            if usage > budget['diskMB'] * 1024**2 and 'disk_budget_exceeded' not in breaches:
                breaches.append('disk_budget_exceeded')
            if stop_path.exists() or breaches:
                for role in ['host', 'join']:
                    work = ROOT / 'tmp/b09' / spec['runId'] / role
                    if work.exists():
                        (work / 'stop.signal').write_text('C experiment operator/resource stop', encoding='ascii')
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    attempt = ROOT / spec['directory']
    try:
        if not attempt.exists():
            run(attempt, spec)
        if not (attempt / 'manifest.json').exists():
            raise RuntimeError('interrupted_attempt_requires_review')
        native_manifest = load(attempt / 'manifest.json')
        for proc in native_manifest['processes'].values():
            runtime = Path(proc['cwd'])
            if sha(runtime / 'game-lib.jar') != JAR_SHA:
                raise ValueError('copied_original_jar_changed')
            for path, h in spec.get('gameInputSHA256', {}).items():
                if sha(GAME / path) != h or sha(runtime / path) != h:
                    raise ValueError('copied_original_resource_changed:' + path)
        versions_valid()
        identity_ok = True
        finish(attempt)
        seal(attempt)
        bundle = build_bundle(attempt)
        strict = {'assessment': evaluate(bundle), 'replays': bundle['replays'],
                  'source': bundle['source'], 'evaluatorSHA256': sha(ROOT / 'scripts/b11_terminal_evaluate.py')}
        atomic(folder / 'strict' / (spec['gameId'] + '.json'), strict)
        from c01_postmatch import extract, report
        try:
            data = extract(attempt)
            atomic(folder / 'analysis' / spec['gameId'] / 'postmatch.json', data)
            (folder / 'analysis' / spec['gameId'] / 'report.md').write_text(report(data), encoding='utf8')
        except (OSError, ValueError, KeyError) as ex:
            atomic(folder / 'analysis' / spec['gameId'] / 'unavailable.json', {'reason': type(ex).__name__ + ':' + str(ex)})
    finally:
        done.set()
        thread.join(timeout=3)
        atomic(folder / 'resources' / (spec['gameId'] + '.json'),
               {'windowsJob': measured(), 'diskBytesObservedAtClose': disk_bytes(specs, folder), 'breaches': breaches,
                'registeredIdentityStable': identity_ok,
                'diskLimitMode': 'admission_reservation_and_periodic_watchdog_not_filesystem_quota',
                'originalRulesModified': False})


if __name__ == '__main__':
    main()

"""Deterministic, bounded original-game parameter loop over a neutral reference bundle."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from b09_common import ROOT, atomic, fingerprint, load, local, now, safe_name, sha
from c03_registry import REGISTRY, register, validate, entrant
from c03_regression import compare


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--id', required=True)
    p.add_argument('--baseline', required=True)
    p.add_argument('--space', required=True)
    p.add_argument('--pairs', type=int, default=2)
    p.add_argument('--game-ms', type=int, default=2400000)
    p.add_argument('--wall-seconds', type=int, default=240)
    a = p.parse_args()
    rid = safe_name(a.id)
    folder = ROOT / 'experiments' / rid
    space = load(a.space)
    if set(space) != {'attackThreshold'} or not space['attackThreshold'] or len(space['attackThreshold']) > 3:
        raise ValueError('bounded_reference_parameter_space_required')
    if any(type(v) is not int or not 1 <= v <= 100 for v in space['attackThreshold']):
        raise ValueError('invalid_threshold')
    folder.mkdir(parents=True, exist_ok=False)
    baseline_path = local(a.baseline)
    baseline = validate(baseline_path)
    plan = {'schema': 'pc115-optimization/1', 'id': rid, 'createdAt': now(), 'search': 'deterministic_grid',
            'space': space, 'baselineVersionSHA256': sha(baseline_path / 'version.json'), 'baselinePath': baseline_path.relative_to(ROOT).as_posix(),
            'gates': {'minNaturalGames': 8, 'maxIncompleteFraction': 0, 'requireAllReplays': True,
                      'candidateMetricMinimums': {'peakCompleteFactories': 1}},
            'candidates': [], 'activeVersion': baseline_path.relative_to(ROOT).as_posix(),
            'status': 'RUNNING', 'formalRanking': False,
            'decisionRule': 'retain only if all technical gates, >=8 natural games balanced by slot and Wilson lower95>0.5; otherwise reject promotion'}
    atomic(folder / 'optimization.json', plan)
    for i, threshold in enumerate(space['attackThreshold']):
        version = rid + '-c' + str(i + 1)
        source = folder / 'candidate-source' / version
        shutil.copytree(baseline_path / 'bundle', source)
        for path in source.rglob('*'):
            if path.is_file():
                path.chmod(0o644)
        parameters = load(source / 'parameters.json')
        parameters['attackThreshold'] = threshold
        atomic(source / 'parameters.json', parameters)
        candidate_path = register(baseline['agentId'], version, source, baseline['entry'], parent=baseline_path,
                                  known_issues=['Experimental parameter candidate; no predeclared strength benefit.'])
        record = {'versionPath': candidate_path.relative_to(ROOT).as_posix(), 'parameters': parameters,
                  'parentBundleSHA256': baseline['bundleSHA256'], 'candidateBundleSHA256': validate(candidate_path)['bundleSHA256'],
                  'status': 'REGISTERED', 'basis': 'test increased early-game attack threshold; hypothesis only'}
        plan['candidates'].append(record)
        atomic(folder / 'optimization.json', plan)
        experiment = folder / 'matches' / version
        config = {'id': version, 'pairs': a.pairs, 'outerRate': 32,
                  'entrants': [entrant(candidate_path, 'candidate'), entrant(baseline_path, 'baseline')],
                  'budget': {'maxConcurrentMatches': 1, 'maxGames': 2*a.pairs, 'cpuPercent': 25, 'memoryMB': 4096,
                             'diskMB': 12288, 'gameMs': a.game_ms, 'wallSeconds': a.wall_seconds}}
        atomic(folder / (version + '-config.json'), config)
        def call(args, logname):
            with (folder / logname).open('xb') as log:
                return subprocess.run([sys.executable, str(ROOT / 'scripts/c02_experiment.py'), *args],
                       stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0).returncode
        create_exit = call(['create', '--dir', str(experiment), '--config', str(folder / (version + '-config.json'))], version + '-create.log')
        if create_exit:
            record.update(status='FAILED_PRESERVED', reason='create_failed', decision='REJECT_PROMOTION_KEEP_BASELINE')
        else:
            run_exit = call(['run', '--dir', str(experiment)], version + '-run.log')
            result = compare(experiment, 'candidate', plan['gates'])
            atomic(folder / (version + '-comparison.json'), result)
            record.update(status='ANALYZED', runnerExit=run_exit, experiment=experiment.relative_to(ROOT).as_posix(),
                          comparisonSHA256=sha(folder / (version + '-comparison.json')),
                          naturalGames=result['naturalGames'], naturalWinRate=result['naturalWinRate'], decision=result['decision'],
                          nextBasis='collect larger preregistered independent samples before strength claims' if result['naturalGames'] < 8 else 'follow recorded technical gates and uncertainty')
            if result['decision'] == 'RETAIN_CANDIDATE':
                plan['activeVersion'] = candidate_path.relative_to(ROOT).as_posix()
            for path in [candidate_path, baseline_path]:
                atomic(path / 'records' / (version + '.json'), {'experiment': experiment.relative_to(ROOT).as_posix(),
                       'versionSHA256': sha(path / 'version.json'), 'comparisonSHA256': record['comparisonSHA256'],
                       'decision': result['decision'], 'registeredAt': now()})
        atomic(folder / 'optimization.json', plan)
    validate(baseline_path)
    plan['status'] = 'COMPLETE'
    atomic(folder / 'optimization.json', plan)
    lines = ['# 最小自主参数实验 ' + rid, '',
             '确定性参数生成 → 完整版本冻结 → 原版换边比赛 → 封存与严格录像校验 → 指标/不确定性 → 自动决策。', '',
             '| 参数 | 自然局数 | 候选自然胜率 | 决策 |', '|---|---:|---:|---|']
    for r in plan['candidates']:
        lines.append(f"| {r['parameters']} | {r.get('naturalGames', 0)} | {r.get('naturalWinRate')} | {r['decision']} |")
    lines += ['', '保留版本：' + plan['activeVersion'], '',
              '拒绝推广不证明候选更弱；预算、技术门禁或样本不足均可阻止推广。未修改选手冻结作品，无离线模拟计入原版局数。']
    (folder / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(json.dumps({'status': plan['status'], 'activeVersion': plan['activeVersion'], 'candidates': plan['candidates']}))


if __name__ == '__main__':
    main()

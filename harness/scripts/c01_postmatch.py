"""Sealed organizer records -> evidence-labelled analysis; never reads entrant policy logs."""
import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path

from b09_common import ROOT, atomic, load, local, sha
from b09_referee import verify_seal

SCHEMA = 'pc115-postmatch/1'


def stream(path):
    path = Path(path)
    opener = path.open if path.exists() else Path(str(path) + '.gz').open
    if not path.exists():
        with gzip.open(str(path) + '.gz', 'rt', encoding='utf8') as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)
    else:
        with opener(encoding='utf-8-sig') as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def life(path, creator_ids):
    facts = collections.Counter()
    requests = collections.defaultdict(set)
    products = {}
    hp_changes = 0
    for x in stream(path):
        fact = x['fact']
        facts[fact] += 1
        rid = x.get('requestId')
        if rid:
            requests[rid].add(fact)
        if fact == 'native_product_returned':
            p = x['data'].get('product')
            if p and x.get('subjectId') in creator_ids:
                products[p['id']] = {'id': p['id'], 'type': p['type'], 'frame': x['engineFrame'], 'certainty': 'CONFIRMED'}
        if fact == 'full_frame_target_hp_progress' and x['data'].get('after', 0) < x['data'].get('before', 0):
            hp_changes += 1
    by_fact = collections.Counter(f for fs in requests.values() for f in fs)
    submitted = {rid for rid, fs in requests.items() if 'adapter_request_received' in fs}
    dispatched = {rid for rid, fs in requests.items() if 'native_dispatch_entered' in fs}
    executed = {rid for rid, fs in requests.items() if 'native_executor_entered' in fs}
    return {'certainty': 'CONFIRMED', 'rawFactCounts': dict(facts),
            'distinctRequestsByFact': dict(by_fact), 'submittedRequests': len(submitted),
            'dispatchedRequests': len(dispatched & submitted), 'executorLinkedRequests': len(executed & submitted),
            'submittedWithoutDispatchEvidence': len(submitted - dispatched),
            'submittedWithoutExecutorEvidence': len(submitted - executed),
            'confirmedProducts': list(products.values()), 'targetHpDecreaseSamples': hp_changes,
            'attackSuccess': {'certainty': 'UNKNOWN', 'reason': 'executor and HP change do not establish exclusive attacker or request credit'},
            'scope': 'request keys internal; dispatch is not execution; actions may have production hooks without military executor'}


def is_factory(t):
    return 'factory' in t.lower()


def timeline(witnesses, slot):
    result, events, previous = [], [], {}
    initial_ids = None
    for w in witnesses:
        units = [u for u in w['units'] if u['player'] == slot and not u['dead']]
        current = {u['id']: u for u in units}
        if initial_ids is None:
            initial_ids = set(current)
        counts = collections.Counter(u['type'] for u in units)
        complete = collections.Counter(u['type'] for u in units if u['built'] >= 1)
        positions = [{'id': u['id'], 'type': u['type'], 'x': u['x'], 'y': u['y'], 'hp': u['hp'],
                      'built': u['built'], 'taskKinds': [q['kind'] for q in u['tasks']]} for u in units]
        prior_ms = result[-1]['gameTimeMs'] if result else w['by']
        for uid, u in current.items():
            old = previous.get(uid)
            if old and u['hp'] < old['hp']:
                events.append({'kind': 'NET_HP_DECREASE', 'id': uid, 'type': u['type'], 'certainty': 'CONFIRMED',
                               'fromMs': prior_ms, 'toMs': w['by'], 'delta': u['hp'] - old['hp'], 'cause': 'UNKNOWN'})
            if old and old['type'] != u['type']:
                events.append({'kind': 'TYPE_CHANGED', 'id': uid, 'before': old['type'], 'after': u['type'],
                               'fromMs': prior_ms, 'toMs': w['by'], 'certainty': 'CONFIRMED'})
            if old and old['built'] < 1 <= u['built']:
                events.append({'kind': 'CONSTRUCTION_COMPLETED_BY_SAMPLE', 'id': uid, 'type': u['type'],
                               'fromMs': prior_ms, 'toMs': w['by'], 'certainty': 'CONFIRMED'})
        for uid, old in previous.items():
            if uid not in current:
                events.append({'kind': 'OBJECT_DISAPPEARED', 'id': uid, 'type': old['type'], 'certainty': 'INFERRED',
                               'fromMs': prior_ms, 'toMs': w['by'], 'interpretation': 'removal/loss candidate; death, transport and transformation not distinguished'})
        result.append({'frame': w['frame'], 'gameTimeMs': w['by'], 'credits': w['credits'][slot],
                       'certainty': 'CONFIRMED', 'aliveByType': dict(counts), 'completeByType': dict(complete),
                       'builders': counts['builder'], 'factories': sum(n for t, n in counts.items() if is_factory(t)),
                       'completeFactories': sum(n for t, n in complete.items() if is_factory(t)),
                       'extractorsByLevel': {t: n for t, n in counts.items() if t.startswith('extractor')},
                       'units': positions})
        previous = current
    # 资金阈值只作诊断。
    cash_stalls = []
    began = None
    for r in result:
        if r['credits'] >= 5000 and r['completeFactories'] > 0:
            if began is None:
                began = r['gameTimeMs']
        else:
            if began is not None and r['gameTimeMs'] - began >= 60000:
                cash_stalls.append({'fromMs': began, 'toMs': r['gameTimeMs'], 'certainty': 'INFERRED'})
            began = None
    if began is not None and result[-1]['gameTimeMs'] - began >= 60000:
        cash_stalls.append({'fromMs': began, 'toMs': result[-1]['gameTimeMs'], 'certainty': 'INFERRED'})
    return result, events, cash_stalls


def extract(attempt):
    attempt = local(attempt)
    receipt = attempt / 'archive-seal.json'
    if not receipt.is_file():
        raise ValueError('postmatch_requires_closed_verified_seal')
    seal = verify_seal(receipt)
    # 封存必须覆盖输入。
    required = ['manifest.json', 'adjudication.json'] + [f'native/{role}/{name}' for role in ['host', 'join']
                for name in ['internal.json', 'state-samples.jsonl', 'events.jsonl']]
    for name in required:
        if (attempt / name).relative_to(ROOT).as_posix() not in seal['filesSHA256']:
            raise ValueError('analysis_source_outside_seal:' + name)
    m, a = load(attempt / 'manifest.json'), load(attempt / 'adjudication.json')
    if m['phases'][-1]['phase'] != 'NATIVE_PROCESSES_CLOSED':
        raise ValueError('world_not_closed')
    natives = {role: load(attempt / 'native' / role / 'internal.json') for role in ['host', 'join']}
    native = natives['host']
    ws = {w['witness']['frame']: w['witness'] for w in stream(attempt / 'native/host/state-samples.jsonl')}
    if native.get('finalWitness'):
        ws[native['finalWitness']['frame']] = native['finalWitness']
    ordered = [ws[k] for k in sorted(ws)]
    players = []
    for role in ['host', 'join']:
        slot = m['assignment'][role]['slot']
        points, events, stalls = timeline(ordered, slot)
        initial = [u for u in native['initial']['units'] if u['team'] == slot]
        final_units = [u for u in natives[role]['final'].get('units', []) if u['team'] == slot and not u['dead']]
        military = [u for u in final_units if u['movement'] != 'NONE' and u['type'] not in ['builder', 'scout']]
        final_witness = natives[role].get('finalWitness')
        own_final = natives[role]['final']
        players.append({'entrant': m['assignment'][role]['entrant'], 'slot': slot,
                        'entrySHA256': m['processes'][role]['agent']['SHA256'],
                        'spawn': [{'type': u['type'], 'x': u['x'], 'y': u['y']} for u in initial],
                        'timeline': points, 'events': events,
                        'final': {'credits': final_witness['credits'][slot] if final_witness else None,
                                  'aliveByType': dict(collections.Counter(u['type'] for u in final_units)),
                                  'combatMobileUnits': len(military) if 'units' in own_final else None,
                                  'frame': own_final['frame'], 'source': 'own_native_terminal',
                                  'certainty': 'CONFIRMED' if final_witness and 'units' in own_final else 'UNKNOWN'},
                        'timelineSource': 'organizer_host_witness; own final is separately frame-labelled',
                        'commands': life(attempt / 'native' / role / 'events.jsonl',
                                         {u['id'] for w in ordered for u in w['units'] if u['player'] == slot}),
                        'cashAccumulationWindows': stalls,
                        'productionQueueTimeline': {'certainty': 'UNKNOWN', 'reason': 'not present in trusted historical witness'},
                        'baseThreatReaction': {'certainty': 'UNKNOWN', 'reason': 'no validated threat radius or causal response definition'},
                        'majorAttacksAndDefences': {'certainty': 'UNKNOWN', 'reason': 'waypoints and movement alone do not prove battle outcome'}})
    identities = {name: seal['filesSHA256'][(attempt / name).relative_to(ROOT).as_posix()] for name in required}
    return {'schema': SCHEMA, 'matchId': m['matchId'], 'gameId': m['gameId'], 'attemptId': m['attemptId'],
            'visibility': 'ORGANIZER_PRIVATE_POSTMATCH', 'releasedAfterSeal': True,
            'result': {'terminalReason': a['terminalReason'], 'naturalWinner': a['naturalWinner'],
                       'scoreEligible': a['scoreEligible'], 'adjudicatedResult': a['adjudicatedResult'],
                       'certainty': 'CONFIRMED' if a['scoreEligible'] else 'UNKNOWN',
                       'winnerAuthority': 'original_complementary_live_terminal_not_force_or_credits', 'formalRanking': False},
            'game': {'jarSHA256': m['jarBefore'], 'mapSHA256': m['mapSHA256'],
                     'frame': native['final']['frame'], 'gameTimeMs': native['final']['gameTimeMs'],
                     'seed': native['networkInitial']['seed'], 'setupSeed': native['networkInitial']['setupSeed'],
                     'determinism': 'UNKNOWN', 'synchronization': a['synchronization'], 'replays': a['replayAcceptance'],
                     'failure': m['failure'], 'agentExits': {role: m['processes'][role]['agent'].get('exit') for role in ['host', 'join']}},
            'players': players,
            'provenance': {'sealPath': receipt.relative_to(ROOT).as_posix(), 'sealSHA256': sha(receipt),
                           'sourceSHA256': identities, 'extractorSHA256': sha(Path(__file__)),
                           'evidenceLevel': 'E3 local original network/replay evidence; no new E4 certification',
                           'telemetrySource': 'organizer native world witness, not entrant private decision logs',
                           'sampling': 'actual sampled frames plus terminal; intervals are bounds, not exact event times',
                           'interpretation': {'CONFIRMED': 'direct native state or hook fact', 'INFERRED': 'labelled state difference hypothesis', 'UNKNOWN': 'unavailable or unvalidated attribution'}}}


def release_summary(data):
    # 公开导出使用白名单。
    return {'schema': SCHEMA + '-public', 'matchId': data['matchId'], 'gameId': data['gameId'],
            'releasedAfterSeal': True, 'visibility': 'PUBLIC_POSTMATCH_SUMMARY', 'result': data['result'],
            'gameTimeMs': data['game']['gameTimeMs'], 'frame': data['game']['frame'],
            'players': [{'entrant': p['entrant'], 'slot': p['slot'], 'entrySHA256': p['entrySHA256'], 'final': p['final']} for p in data['players']],
            'replays': {role: {'SHA256': r.get('SHA256'), 'accepted': r['accepted']} for role, r in data['game']['replays'].items()},
            'sealSHA256': data['provenance']['sealSHA256']}


def report(data):
    lines = ['# 赛后分析 ' + data['gameId'], '',
             f"原版结果：{data['result']['terminalReason']}；胜者：{data['result']['naturalWinner']}；非排名研究。",
             f"时长 {data['game']['gameTimeMs']/1000:.3f}s，终帧 {data['game']['frame']}。", '',
             '| 选手 | slot | 终态资金 | 存活移动战斗单位 | 提交请求 | 有分派证据 | 有执行器证据 |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for p in data['players']:
        c = p['commands']
        lines.append(f"| {p['entrant']} | {p['slot']} | {p['final']['credits']} | {p['final']['combatMobileUnits']} | {c['submittedRequests']} | {c['dispatchedRequests']} | {c['executorLinkedRequests']} |")
    lines += ['', '胜负由双端原版终局及封存裁判决定。存活兵力与资金不决定胜者。', '',
              'CONFIRMED：原版采样资金、对象、位置、净 HP 变化、分派/执行器事实与产品 hook。',
              'INFERRED：对象消失可能为损失；资金≥5000且有完工厂持续≥60秒是积累候选，不证明停产。',
              'UNKNOWN：历史队列、精确死亡、伤害来源、指定攻击战果、基地威胁后的策略因果。', '',
              '对象消失不是可见敌方死亡证明。采样遗漏的对象可能在两个采样间生产并损失。',
              '本报告为封存后的组织者数据，不注入运行中 Agent API。私有策略日志未读取。', '',
              '证据 seal SHA256：' + data['provenance']['sealSHA256']]
    return '\n'.join(lines) + '\n'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('attempt')
    p.add_argument('--out', required=True)
    p.add_argument('--public-summary', action='store_true')
    a = p.parse_args()
    data = extract(a.attempt)
    out = local(a.out)
    if out.exists():
        raise ValueError('existing_analysis_preserved')
    out.mkdir(parents=True)
    atomic(out / 'postmatch.json', release_summary(data) if a.public_summary else data)
    if not a.public_summary:
        (out / 'report.md').write_text(report(data), encoding='utf8')
    print(json.dumps({'gameId': data['gameId'], 'result': data['result'], 'output': str(out)}))


if __name__ == '__main__':
    main()

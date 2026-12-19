"""Conservative paired regression statistics; technical gates and strength are separate."""
import argparse
import json
import math
from statistics import mean
from b09_common import ROOT, atomic, load, local, sha
from c02_experiment import verify, summary as experiment_summary
from b11_terminal_evaluate import build_bundle, evaluate
from c01_postmatch import extract


def wilson(wins, n, z=1.959963984540054):
    if not n:
        return None
    p = wins / n
    d = 1 + z*z/n
    center = (p + z*z/(2*n))/d
    margin = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / d
    return [max(0, center - margin), min(1, center + margin)]


def compare(folder, candidate, gates=None):
    folder = local(folder)
    state, summary = load(folder / 'experiment.json'), load(folder / 'summary.json')
    verify(folder, state)
    if summary != experiment_summary(folder, state):
        raise ValueError('summary_not_recomputed_from_sealed_attempts')
    gates = gates or {'minNaturalGames': 8, 'maxIncompleteFraction': 0, 'requireAllReplays': True}
    names = [e['id'] for e in state['config']['entrants']]
    if candidate not in names:
        raise ValueError('candidate_not_in_experiment')
    baseline = next(n for n in names if n != candidate)
    observations = []
    for game in summary['games']:
        if game['status'] != 'SEALED':
            continue
        directory = ROOT / game['directory']
        m = load(directory / 'manifest.json')
        a = load(directory / 'adjudication.json')
        analysis_path = folder / 'analysis' / game['gameId'] / 'postmatch.json'
        data = extract(directory) if analysis_path.exists() else None
        strict_bundle = build_bundle(directory)
        assessment = evaluate(strict_bundle)
        roles = {v['entrant']: k for k, v in m['assignment'].items()}
        native = load(directory / 'native' / roles[candidate] / 'internal.json')
        slot = m['assignment'][roles[candidate]]['slot']
        players = {p['entrant']: p for p in data['players']} if data else {}
        strict_replays = len(strict_bundle['replays']) == 2 and all(r.get('accepted') for r in strict_bundle['replays'].values())
        eligible = bool(a['scoreEligible'] and strict_replays and assessment.get('supportedWinner') == a['naturalWinner'])
        obs = {'gameId': game['gameId'], 'candidateSlot': slot, 'eligible': eligible,
               'winner': a['naturalWinner'], 'terminalReason': a['terminalReason'], 'gameMs': native['final']['gameTimeMs'],
               'startupSucceeded': all('agent' in p for p in m['processes'].values()) and any(p['phase'] == 'RUNNING' for p in m['phases']),
               'agentExits': [p.get('agent', {}).get('exit') for p in m['processes'].values()],
               'replaysAccepted': strict_replays,
               'syncClean': bool(a.get('synchronization')) and not a['synchronization']['witnessDifferences'] and not a['synchronization']['checksumDifferences'],
               'failure': m['failure'], 'sealSHA256': game['sealSHA256']}
        if players:
            for n in names:
                rows = players[n]['timeline']
                obs[n] = {'finalCredits': players[n]['final']['credits'], 'finalCombatMobile': players[n]['final']['combatMobileUnits'],
                          'peakCompleteFactories': max((r['completeFactories'] for r in rows), default=0),
                          'confirmedProducts': len(players[n]['commands']['confirmedProducts'])}
        observations.append(obs)
    eligible = [o for o in observations if o['eligible']]
    wins = sum(o['winner'] == candidate for o in eligible)
    n, total = len(eligible), len(state['games'])
    incomplete = 1 - n / total
    by_slot = {}
    for slot in [0, 1]:
        selected = [o for o in eligible if o['candidateSlot'] == slot]
        won = sum(o['winner'] == candidate for o in selected)
        by_slot[str(slot)] = {'wins': won, 'n': len(selected), 'rate': won/len(selected) if selected else None,
                              'wilson95': wilson(won, len(selected))}
    checks = {'allAttemptsRecorded': len(observations) == total,
              'allStarted': len(observations) == total and all(o['startupSucceeded'] for o in observations),
              'normalAgentExit': len(observations) == total and all(o['agentExits'] == [0, 0] for o in observations),
              'synchronization': len(observations) == total and all(o['syncClean'] for o in observations),
              'nativeNaturalMinimum': n >= gates.get('minNaturalGames', 8),
              'incompleteFraction': incomplete <= gates.get('maxIncompleteFraction', 0),
              'replays': not gates.get('requireAllReplays', True) or (len(observations) == total and all(o['replaysAccepted'] for o in observations))}
    for key, minimum in gates.get('candidateMetricMinimums', {}).items():
        values = [o[candidate][key] for o in observations if candidate in o and key in o[candidate]]
        checks['metric:' + key] = len(values) == total and min(values) >= minimum
    interval = wilson(wins, n)
    technical = all(checks.values())
    balanced = all(by_slot[str(slot)]['n'] >= gates.get('minNaturalGames', 8)//2 for slot in [0, 1])
    decision = 'RETAIN_CANDIDATE' if technical and balanced and interval and interval[0] > .5 else 'REJECT_PROMOTION_KEEP_BASELINE'
    metrics = {}
    for key in ['finalCredits', 'finalCombatMobile', 'peakCompleteFactories', 'confirmedProducts']:
        selected = [o for o in observations if candidate in o and baseline in o]
        metrics[key] = {'candidateMean': mean(o[candidate][key] for o in selected) if selected else None,
                        'baselineMean': mean(o[baseline][key] for o in selected) if selected else None,
                        'pairedDifferenceMean': mean(o[candidate][key]-o[baseline][key] for o in selected) if selected else None,
                        'n': len(selected), 'scope': 'descriptive outcomes; not causal or time-normalized strength'}
    return {'schema': 'pc115-regression/1', 'candidate': candidate, 'baseline': baseline, 'scheduled': total,
            'naturalGames': n, 'naturalWins': wins, 'naturalWinRate': wins/n if n else None, 'wilson95': interval,
            'byCandidateSlot': by_slot, 'incompleteFraction': incomplete,
            'averageGameSeconds': mean(o['gameMs']/1000 for o in observations) if observations else None,
            'metrics': metrics, 'gates': gates, 'gateChecks': checks, 'technicalGatePass': technical, 'decision': decision,
            'games': observations, 'summarySHA256': sha(folder / 'summary.json'),
            'statisticalCaveat': 'Wilson intervals are descriptive under binomial assumptions. Games share map/opponent and may be dependent; no causal significance claim. No promotion on two wins.',
            'formalRanking': False}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--dir', required=True)
    p.add_argument('--candidate', required=True)
    p.add_argument('--gates')
    p.add_argument('--out', required=True)
    a = p.parse_args()
    out = local(a.out)
    if out.exists():
        raise ValueError('existing_regression_preserved')
    result = compare(a.dir, a.candidate, load(a.gates) if a.gates else None)
    atomic(out, result)
    print(json.dumps({k: result[k] for k in ['naturalGames', 'naturalWinRate', 'wilson95', 'decision']}))


if __name__ == '__main__':
    main()

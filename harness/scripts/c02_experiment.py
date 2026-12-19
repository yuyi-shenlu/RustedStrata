"""Serial resumable experiments over the existing original native match worker."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from b09_common import ROOT, GAME, JAR_SHA, MAP, MAP_SHA, atomic, exclusive, fingerprint, load, local, now, safe_name, sha
from b09_referee import verify_seal
from c02_worker import disk_bytes


def platform_pins():
    paths = [p for p in (ROOT / 'scripts').iterdir() if p.suffix in ['.py', '.java']]
    paths += list((ROOT / 'schemas').glob('*.json'))
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in paths}


def persist(folder, state, event):
    state['revision'] += 1
    state['updatedAt'] = now()
    state['lastEvent'] = event
    atomic(folder / 'checkpoints' / f"{state['revision']:06}.json", state)
    atomic(folder / 'experiment.json', state)


def verify(folder, state, for_run=False):
    if state != load(folder / 'checkpoints' / f"{state['revision']:06}.json"):
        raise ValueError('checkpoint_mismatch')
    if fingerprint(state['config']) != state['configSHA256']:
        raise ValueError('config_changed')
    if for_run:
        for entrant in state['config']['entrants']:
            if entrant.get('registeredVersion'):
                from c03_registry import validate
                version_path = ROOT / entrant['registeredVersion']
                validate(version_path)
                if sha(version_path / 'version.json') != entrant['versionSHA256']:
                    raise ValueError('registered_version_replaced')
        for path, h in state['specSHA256'].items():
            if sha(ROOT / path) != h:
                raise ValueError('experiment_spec_changed:' + path)
        for path, h in state['platformSHA256'].items():
            if sha(ROOT / path) != h:
                raise ValueError('experiment_platform_changed:' + path)
        for path, h in state['entrantSHA256'].items():
            if sha(ROOT / path) != h:
                raise ValueError('experiment_entrant_changed:' + path)
        for path, h in state['toolSHA256'].items():
            if sha(path) != h:
                raise ValueError('experiment_runtime_changed')
        for path, h in state.get('gameInputSHA256', {}).items():
            if sha(GAME / path) != h:
                raise ValueError('original_resource_changed:' + path)
    for game in state['games']:
        if game.get('sealSHA256'):
            receipt = ROOT / game['directory'] / 'archive-seal.json'
            if sha(receipt) != game['sealSHA256']:
                raise ValueError('experiment_seal_replaced')
            verify_seal(receipt)
            for path, h in game.get('derivedSHA256', {}).items():
                if sha(ROOT / path) != h:
                    raise ValueError('derived_experiment_evidence_changed:' + path)


def create(folder, config):
    folder = local(folder)
    folder.relative_to(ROOT / 'experiments')
    c = load(config)
    budget = c['budget']
    if budget['maxConcurrentMatches'] != 1:
        raise ValueError('parallel_not_yet_validated_use_serial_one')
    if type(c['pairs']) is not int or not 1 <= c['pairs'] <= 100:
        raise ValueError('pair_count_out_of_range')
    if budget['maxGames'] < 2 * c['pairs'] or not 1 <= budget['cpuPercent'] <= 100 or budget['memoryMB'] < 1024:
        raise ValueError('invalid_resource_budget')
    if budget['diskMB'] < 2048 or budget['gameMs'] <= 0 or budget['wallSeconds'] <= 0:
        raise ValueError('invalid_game_or_disk_budget')
    if len(c['entrants']) != 2 or len({safe_name(e['id']) for e in c['entrants']}) != 2:
        raise ValueError('exactly_two_distinct_entrant_ids_required')
    if sha(GAME / 'game-lib.jar') != JAR_SHA or sha(GAME / MAP) != MAP_SHA:
        raise ValueError('original_identity_mismatch')
    entrant_pins = {}
    for e in c['entrants']:
        if e.get('registeredVersion'):
            from c03_registry import entrant as registered_entrant
            if registered_entrant(ROOT / e['registeredVersion'], e['id']) != e:
                raise ValueError('registered_entrant_descriptor_mismatch')
        script = local(ROOT / e['script'])
        source = local(ROOT / e.get('sourceDir', str(script.parent.relative_to(ROOT))))
        script.relative_to(source)
        for path in source.rglob('*'):
            if path.is_symlink():
                raise ValueError('entrant_symlink_forbidden')
            if path.is_file():
                entrant_pins[path.relative_to(ROOT).as_posix()] = sha(path)
    native_config = load(ROOT / 'configs/b09-competition.json')
    native_config.update(entrants=c['entrants'], safetyGameMs=budget['gameMs'], safetyWallSeconds=budget['wallSeconds'],
                         outerRateMultiplier=c.get('outerRate', 32), ruleVersion='C nonranking serial original experiment; exceptions UNSCORED')
    game_inputs = {p.relative_to(GAME).as_posix(): sha(p) for top in ['assets', 'libs'] for p in (GAME / top).rglob('*') if p.is_file()}
    folder.mkdir(parents=True, exist_ok=False)
    games = []
    names = [e['id'] for e in c['entrants']]
    for index in range(2 * c['pairs']):
        gid = f'G{index+1:03}'
        seats = names if index % 2 == 0 else names[::-1]
        # 换边也交换房主身份。
        assignment = {'host': {'entrant': seats[0], 'slot': 0}, 'join': {'entrant': seats[1], 'slot': 1}}
        rid = 'c-' + uuid.uuid4().hex
        directory = (folder / 'games' / gid / 'A01').relative_to(ROOT).as_posix()
        spec = {'matchId': safe_name(c['id']), 'gameId': gid, 'attemptId': 'A01', 'runId': rid, 'directory': directory,
                'assignment': assignment, 'config': native_config, 'experimentBudget': budget,
                'gameInputSHA256': game_inputs,
                'entrants': {e['id']: e for e in c['entrants']}}
        atomic(folder / 'specs' / (gid + '.json'), spec)
        games.append({'gameId': gid, 'directory': directory, 'status': 'PENDING'})
    state = {'schema': 'pc115-experiment/1', 'revision': 0, 'createdAt': now(), 'phase': 'CREATED',
             'config': c, 'configSHA256': fingerprint(c), 'platformSHA256': platform_pins(), 'entrantSHA256': entrant_pins,
             'toolSHA256': {str(Path): sha(Path) for Path in [sys.executable, shutil.which('java'), shutil.which('javac')]},
             'gameInputSHA256': game_inputs,
             'specSHA256': {p.relative_to(ROOT).as_posix(): sha(p) for p in (folder / 'specs').glob('*.json')},
             'games': games, 'attemptPolicy': 'one attempt per scheduled game; never automatic retry or timeout draw'}
    persist(folder, state, 'created')
    return state


def summary(folder, state):
    wins = {e['id']: 0 for e in state['config']['entrants']}
    games = []
    for game in state['games']:
        entry = {'gameId': game['gameId'], 'status': game['status'], 'directory': game['directory']}
        if game.get('sealSHA256'):
            a = load(ROOT / game['directory'] / 'adjudication.json')
            strict = load(folder / 'strict' / (game['gameId'] + '.json'))
            accepted = all(r.get('accepted') for r in strict['replays'].values()) and len(strict['replays']) == 2
            eligible = a['scoreEligible'] and accepted and strict['assessment'].get('supportedWinner') == a['naturalWinner']
            if eligible:
                wins[a['naturalWinner']] += 1
            entry.update(terminalReason=a['terminalReason'], naturalWinner=a['naturalWinner'], researchEligible=eligible,
                         strictReplaysAccepted=accepted, sealSHA256=game['sealSHA256'])
        games.append(entry)
    return {'schema': 'pc115-experiment-summary/1', 'id': state['config']['id'], 'phase': state['phase'],
            'scheduled': len(games), 'sealed': sum(bool(g.get('sealSHA256')) for g in games),
            'naturalWins': wins, 'games': games, 'formalRanking': False, 'timeoutResult': 'UNSCORED_NOT_DRAW'}


def resume(folder, max_games=None):
    state = load(folder / 'experiment.json')
    verify(folder, state, not all(g.get('sealSHA256') for g in state['games']))
    specs = [load(p) for p in (folder / 'specs').glob('*.json')]
    done = 0
    for game in state['games']:
        if game.get('sealSHA256'):
            continue
        verify(folder, state, True)
        if (folder / 'stop.request').exists() or (max_games is not None and done >= max_games):
            state['phase'] = 'PAUSED'
            persist(folder, state, 'safe_between_game_pause')
            break
        if disk_bytes(specs, folder) + 2048 * 1024**2 > state['config']['budget']['diskMB'] * 1024**2:
            state['phase'] = 'PAUSED_DISK_ADMISSION'
            persist(folder, state, 'insufficient_reserved_disk_budget')
            break
        if shutil.disk_usage(ROOT).free < 2048 * 1024**2:
            raise RuntimeError('insufficient_volume_free_space')
        directory = ROOT / game['directory']
        if directory.exists() and not (directory / 'manifest.json').exists():
            state['phase'] = 'INTERRUPTED_REQUIRES_REVIEW'
            persist(folder, state, 'no_midgame_world_relaunch')
            raise RuntimeError('interrupted_original_attempt_preserved_no_automatic_retry')
        game['status'] = 'RUNNING'
        state['phase'] = 'RUNNING'
        persist(folder, state, 'starting_' + game['gameId'])
        log_path = folder / (game['gameId'] + '-' + uuid.uuid4().hex[:8] + '-worker.log')
        with log_path.open('xb') as log:
            cmd = [sys.executable, str(ROOT / 'scripts/c02_worker.py'), '--spec', str(folder / 'specs' / (game['gameId'] + '.json')),
                   '--experiment', folder.relative_to(ROOT).as_posix()]
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUTF8='1'),
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            game['workerPid'] = proc.pid
            persist(folder, state, 'worker_spawned_' + game['gameId'])
            try:
                game['workerExit'] = proc.wait(timeout=state['config']['budget']['wallSeconds'] + 600)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=15)
                game['workerExit'] = 'TOTAL_WORKER_WALL_BUDGET'
        receipt = directory / 'archive-seal.json'
        if receipt.exists() and (folder / 'strict' / (game['gameId'] + '.json')).exists():
            verify_seal(receipt)
            game.update(status='SEALED', sealSHA256=sha(receipt))
            derived = [folder / 'strict' / (game['gameId'] + '.json'), folder / 'resources' / (game['gameId'] + '.json')]
            derived += list((folder / 'analysis' / game['gameId']).rglob('*'))
            game['derivedSHA256'] = {p.relative_to(ROOT).as_posix(): sha(p) for p in derived if p.is_file()}
        else:
            game['status'] = 'FAILED_PRESERVED'
            state['phase'] = 'INTERRUPTED_REQUIRES_REVIEW'
        persist(folder, state, 'closed_' + game['gameId'])
        atomic(folder / 'summary.json', summary(folder, state))
        done += 1
        if game['status'] != 'SEALED':
            break
    else:
        state['phase'] = 'COMPLETE'
        persist(folder, state, 'all_scheduled_attempts_preserved')
    verify(folder, state)
    result = summary(folder, state)
    atomic(folder / 'summary.json', result)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['create', 'run', 'status', 'verify', 'stop', 'clear-stop'])
    p.add_argument('--dir', required=True)
    p.add_argument('--config')
    p.add_argument('--max-games', type=int)
    a = p.parse_args()
    folder = local(a.dir)
    if a.command == 'status':
        state = load(folder / 'experiment.json')
        result = summary(folder, state)
        result['revision'] = state['revision']
        print(json.dumps(result, ensure_ascii=False))
        return
    if a.command == 'stop':
        if not (folder / 'experiment.json').exists():
            raise ValueError('experiment_missing')
        (folder / 'stop.request').write_text('operator_requested', encoding='ascii')
        print(json.dumps({'stopRequested': True}))
        return
    with exclusive('c-experiment-' + fingerprint(str(folder).casefold())[:32]):
        if a.command == 'create':
            state = create(folder, a.config)
            result = {'created': str(folder), 'scheduled': len(state['games']), 'configSHA256': state['configSHA256']}
        elif a.command == 'run':
            with exclusive('c-native-serial-slot'):
                result = resume(folder, a.max_games)
        elif a.command == 'clear-stop':
            (folder / 'stop.request').unlink(missing_ok=True)
            result = {'stopCleared': True}
        else:
            state = load(folder / 'experiment.json')
            verify(folder, state)
            result = summary(folder, state)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()

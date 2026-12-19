"""Proposed technical terminal evidence assessment. Never updates official scoring or archives."""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from b09_common import JAR_SHA, ROOT, canonical, load, logical, rows, sha
from b09_referee import inspect_live, validate_replay_output, verify_seal

CONTRACT = 'PROPOSED_TERMINAL_ADJUDICATION_CONTRACT/1.0'
APPROVAL = 'AWAITING_ORGANIZER_APPROVAL'


def identity(path):
    path = Path(path).resolve()
    path.relative_to(ROOT)
    return {'path': path.relative_to(ROOT).as_posix(), 'SHA256': hashlib.sha256(logical(path)).hexdigest()}


def physical_diff(live, replay, *, replay_pair=False, suppression_verified=False):
    """Only native player-F is suppressible, and only across a verified live/replay pair."""
    keys = set(live) | set(replay)
    differences = sorted(key for key in keys if live.get(key) != replay.get(key))
    ignored = []
    valid_F = lambda values: isinstance(values, list) and len(values) == 2 and all(type(v) is bool for v in values)
    if replay_pair and (not valid_F(live.get('eligibleLoss')) or not valid_F(replay.get('eligibleLoss'))):
        return {'equal': False, 'differentFields': sorted(set(differences) | {'eligibleLoss'}), 'narrowSuppressionFields': []}
    if replay_pair and suppression_verified and 'eligibleLoss' in differences:
        a, b = live.get('eligibleLoss'), replay.get('eligibleLoss')
        if valid_F(a) and b == [False, False]:
            differences.remove('eligibleLoss')
            ignored = ['eligibleLoss']
    return {'equal': not differences, 'differentFields': differences, 'narrowSuppressionFields': ignored}


def compare_replay_physics(reference, observed, terminal_frame, *, identity_verified, suppression_verified):
    """Inspect every actual shared witness plus the recorded endpoint, never blanket-drop F."""
    common = sorted(reference.keys() & observed.keys())
    differences = []
    ignored = []
    if identity_verified:
        for frame in common:
            result = physical_diff(reference[frame], observed[frame], replay_pair=True,
                                   suppression_verified=suppression_verified)
            if not result['equal']:
                differences.append({'frame': frame, 'differentFields': result['differentFields']})
            if result['narrowSuppressionFields']:
                ignored.append({'frame': frame, 'fields': result['narrowSuppressionFields']})
    endpoint = terminal_frame in reference and terminal_frame in observed
    return {'accepted': bool(identity_verified and endpoint and common and not differences),
            'identityPairVerified': bool(identity_verified), 'terminalFrameActuallyCompared': terminal_frame if endpoint else None,
            'commonFramesCompared': common, 'physicalDifferences': differences, 'narrowNativeSuppression': ignored,
            'nativeSuppressionProofVerified': bool(suppression_verified),
            'scope': 'actual shared samples and exact recorded endpoint; only verified native F false suppression is exceptional'}


def evaluate(bundle):
    """Pure evidence policy: no frame-distance tolerance and no official score output."""
    out = {'schema': 'b11-terminal-technical-assessment/1', 'contract': CONTRACT, 'approval': APPROVAL,
           'technicalConclusion': 'EVIDENCE_INSUFFICIENT', 'supportedWinner': None,
           'officialScoreEligible': False, 'historicalScorePromotion': False,
           'reasons': [], 'scope': 'sampled shared frames and explicitly reconstructed terminal bridge; not every live frame'}

    def stop(reason, conclusion='EVIDENCE_INSUFFICIENT'):
        out['reasons'].append(reason)
        out['technicalConclusion'] = conclusion
        return out

    if bundle.get('integrityErrors') or not bundle.get('identityVerified'):
        return stop('identity_or_archive_integrity_not_verified')
    failure = bundle.get('failure')
    if failure:
        return stop('external_failure:' + str(failure), 'NON_NATURAL_INTERRUPTION')
    native = bundle.get('native', {})
    if set(native) != {'host', 'join'}:
        return stop('both_live_endpoints_required')
    reasons = [r.get('endReason', '') for r in native.values()]
    if any(any(token in reason for token in ['CONNECTION_LOST', 'DISCONNECT', 'RESYNC']) for reason in reasons):
        return stop('network_or_world_generation_changed', 'NON_NATURAL_INTERRUPTION')
    if any(r.get('status') == 'error' for r in native.values()):
        return stop('native_process_error', 'NON_NATURAL_INTERRUPTION')
    if reasons != ['NATIVE_TERMINAL', 'NATIVE_TERMINAL']:
        return stop('both_native_terminal_observations_required')
    results = [native[r].get('naturalResult') for r in ['host', 'join']]
    if set(results) != {'LOCAL_NATIVE_VICTORY', 'LOCAL_NATIVE_DEFEAT'}:
        return stop('live_winner_conflict', 'NATIVE_RESULT_CONFLICT')
    assignment = bundle.get('assignment', {})
    if set(assignment) != {'host', 'join'} or len({assignment[r].get('entrant') for r in assignment}) != 2 or {assignment[r].get('slot') for r in assignment} != {0, 1}:
        return stop('invalid_explicit_participant_mapping')
    for role, r in native.items():
        flags = r.get('nativeFlags', {})
        victory = r['naturalResult'] == 'LOCAL_NATIVE_VICTORY'
        if flags.get('dq') is not victory or flags.get('dt') is not (not victory):
            return stop('native_result_flag_conflict', 'NATIVE_RESULT_CONFLICT')
        for player in ['p0', 'p1']:
            pf = flags.get(player, [])
            if len(pf) < 4 or pf[3] is not False:
                return stop('surrender_not_proven_false')
    # These player fields are live diagnostics, so playback suppression never applies here.
    for player in ['p0', 'p1']:
        if native['host']['nativeFlags'][player] != native['join']['nativeFlags'][player]:
            return stop('live_player_flags_disagree', 'NATIVE_RESULT_CONFLICT')
    sync = bundle.get('synchronization', {})
    if any(native[r].get('desyncErrors', 0) or native[r].get('resyncCount', 0) for r in native):
        return stop('native_desync_or_resync_seen', 'SYNCHRONIZATION_DISPUTED')
    if sync.get('witnessDifferences') or sync.get('checksumDifferences'):
        return stop('sampled_common_frame_or_checksum_conflict', 'SYNCHRONIZATION_DISPUTED')
    if not sync.get('commonFrames') or not sync.get('commonChecksumGenerations'):
        return stop('common_live_sync_evidence_required')
    replay = bundle.get('replays', {})
    if set(replay) != {'host', 'join'} or any(not replay[r].get('accepted') or not replay[r].get('oneXClipVerified')
            or not replay[r].get('narrowPhysicalValidation', {}).get('accepted') for r in replay):
        return stop('both_original_player_replays_required')
    final = bundle.get('terminalWitnesses', {})
    if set(final) != {'host', 'join'} or any(not v for v in final.values()):
        return stop('both_terminal_physical_witnesses_required')
    if final['host']['frame'] == final['join']['frame']:
        if final['host'] != final['join']:
            return stop('same_frame_terminal_physical_conflict', 'SYNCHRONIZATION_DISPUTED')
        out['technicalConclusion'] = 'NATIVE_TERMINAL_EVIDENCE_SUPPORTED'
        out['reasons'].append('dual_live_result_and_equal_same_frame_terminal_with_native_replays')
    else:
        bridge = bundle.get('terminalBridge', {})
        expected_role = min(final, key=lambda r: final[r]['frame'])
        later_role = 'join' if expected_role == 'host' else 'host'
        if not (bridge.get('identityVerified') and bridge.get('sourceRole') == later_role
                and bridge.get('referenceRole') == expected_role
                and bridge.get('frame') == final[expected_role]['frame']
                and bridge.get('normalNativeEndConfirmed') and bridge.get('checksumMismatchCount') == 0
                and bridge.get('oneXClipVerified') and bridge.get('physicallyEqual')
                and bridge.get('narrowPhysicalValidation', {}).get('accepted')):
            return stop('unaligned_terminal_requires_verified_same_frame_native_replay_bridge')
        if bridge.get('ignoredFields') not in [[], ['eligibleLoss']]:
            return stop('unapproved_replay_field_omission')
        if bridge.get('ignoredFields') and not bridge.get('suppressionProofVerified'):
            return stop('native_F_suppression_proof_required')
        out['technicalConclusion'] = 'NATIVE_RESULT_SUPPORTED_WITH_OBSERVATION_BOUNDARY'
        out['reasons'].append('unequal_stop_frames_have_explicit_same_frame_physical_bridge_not_frame_tolerance')
        out['limitations'] = ['historical first dq/dt core transition and catch-up branch were not recorded',
                              'bounded shared samples do not establish exhaustive live per-frame equality',
                              'replay never supplies the winner; winner comes from complementary original live results']
    out['supportedWinner'] = next(assignment[r]['entrant'] for r in ['host', 'join'] if native[r]['naturalResult'] == 'LOCAL_NATIVE_VICTORY')
    return out


def native_suppression_proof():
    path = ROOT / 'research/rounds/B-11-terminal-native-evidence.json'
    doc = load(path)
    if doc['jarSHA256'] != JAR_SHA:
        return False
    jar = ROOT / 'runtime/pc115-sandbox/game-lib.jar'
    if sha(jar) != JAR_SHA:
        return False
    with zipfile.ZipFile(jar) as archive:
        for item in doc['entries']:
            if (sha(ROOT / item['excerpt']) != item['excerptSHA256']
                    or hashlib.sha256(archive.read(item['class'].replace('.', '/') + '.class')).hexdigest() != item['classSHA256']):
                return False
    return any(item['class'] == 'com.corrodinggames.rts.game.n' for item in doc['entries'])


def replay_frames(folder):
    report = load(folder / 'internal.json')
    observed = {x['witness']['frame']: x['witness'] for x in rows(folder / 'internal.json.samples.jsonl')}
    observed[report['finalWitness']['frame']] = report['finalWitness']
    return report, observed


def recording_frames(recording):
    native = load(recording)
    reference = {x['witness']['frame']: x['witness'] for x in rows(recording.parent / native['sampleFile'])}
    final = native.get('finalWitness')
    if final:
        reference[final['frame']] = final
    return reference


def one_x_clip_verified(player):
    clip = player.get('realtimeClip', {})
    return (clip.get('wallClockPaced') is True and clip.get('wallNanos', 0) >= 2_900_000_000
            and clip.get('endFrame', 0) > clip.get('startFrame', 0)
            and clip.get('endMs', 0) > clip.get('startMs', 0)
            and player.get('initial', {}).get('speed') == 1
            and player.get('initial', {}).get('frameMultiplier') == 1)


def build_bundle(attempt, cross_replay=None):
    """Recompute evidence from sealed native files; input JSON summaries are not trusted alone."""
    attempt = Path(attempt).resolve()
    attempt.relative_to(ROOT)
    before = {name: identity(attempt / name) for name in ['manifest.json', 'archive-seal.json', 'adjudication.json']}
    verify_seal(attempt / 'archive-seal.json')
    manifest = load(attempt / 'manifest.json')
    old = load(attempt / 'adjudication.json')
    live = inspect_live(attempt)
    bundle = {'schema': 'b11-terminal-evidence-bundle/1', 'identityVerified': not live['integrityErrors'],
              'integrityErrors': live['integrityErrors'], 'assignment': manifest['assignment'],
              'failure': manifest['failure']['kind'] if manifest.get('failure') else None,
              'native': {}, 'terminalWitnesses': {}, 'synchronization': live['synchronization'], 'replays': {},
              'source': {'matchId': manifest['matchId'], 'gameId': manifest['gameId'], 'attemptId': manifest['attemptId'],
                         'worldEpoch': manifest['worldEpoch'], 'sealedFiles': before,
                         'originalAdjudicatedResult': old['adjudicatedResult'], 'originalTerminalReason': old['terminalReason']}}
    natives = {}
    suppression_proof = native_suppression_proof()
    for role in ['host', 'join']:
        recording = attempt / 'native' / role / 'internal.json'
        r = load(recording)
        natives[role] = r
        bundle['native'][role] = {key: r.get(key) for key in ['status', 'endReason', 'naturalResult', 'nativeFlags']}
        bundle['native'][role].update({key: r['networkFinal'].get(key) for key in ['desyncErrors', 'resyncCount']})
        bundle['native'][role]['terminalCoreObservations'] = r.get('dispatcher', {}).get('terminalCoreObservations')
        bundle['terminalWitnesses'][role] = r.get('finalWitness')
        rp = manifest['processes'].get(role, {}).get('replay', {})
        evidence = old.get('replayAcceptance', {}).get(role, {})
        folder = Path(evidence['validationPath']) if evidence.get('validationPath') else None
        if not rp.get('nativeClosed') or not rp.get('path') or not Path(rp['path']).exists() or sha(rp['path']) != rp.get('SHA256') or not folder:
            bundle['replays'][role] = {'accepted': False, 'reason': 'missing_unclosed_or_changed_recording'}
            continue
        rm = load(folder / 'manifest.json')
        valid_identity = (rm['input']['SHA256Before'] == rp['SHA256'] == rm['inputSHA256After']
                          and rm.get('jarBefore') == JAR_SHA == rm.get('jarAfter')
                          and rm.get('recording', {}).get('SHA256') == sha(recording)
                          and Path(rm.get('recording', {}).get('path', '')).resolve() == recording.resolve()
                          and Path(rm['input']['path']).resolve() == Path(rp['path']).resolve())
        result = validate_replay_output(folder, recording)
        player, observed = replay_frames(folder)
        strict_physics = compare_replay_physics(recording_frames(recording), observed, r['finalWitness']['frame'],
                                               identity_verified=valid_identity, suppression_verified=suppression_proof)
        clip_verified = one_x_clip_verified(player)
        result['oneXClipVerified'] = clip_verified
        result['narrowPhysicalValidation'] = strict_physics
        result['accepted'] = result['accepted'] and valid_identity and clip_verified and strict_physics['accepted']
        result['evidenceIdentity'] = identity(folder / 'internal.json')
        result['originalReplay'] = {'SHA256': rp['SHA256'], 'bytes': Path(rp['path']).stat().st_size, 'nativeClosed': True}
        result.pop('oneXClip', None)
        bundle['replays'][role] = result
    final = bundle['terminalWitnesses']
    if cross_replay and all(final.values()) and final['host']['frame'] != final['join']['frame']:
        earlier = min(final, key=lambda role: final[role]['frame'])
        later = 'join' if earlier == 'host' else 'host'
        folder = Path(cross_replay).resolve()
        folder.relative_to(ROOT)
        cm = load(folder / 'manifest.json')
        cr, frames = replay_frames(folder)
        reference = attempt / 'native' / earlier / 'internal.json'
        rp = manifest['processes'][later]['replay']
        verified = (cm['input']['SHA256Before'] == rp['SHA256'] == cm['inputSHA256After']
                    and cm.get('jarBefore') == JAR_SHA == cm.get('jarAfter')
                    and cm['recording']['SHA256'] == sha(reference)
                    and Path(cm['recording']['path']).resolve() == reference.resolve()
                    and Path(cm['input']['path']).resolve() == Path(rp['path']).resolve())
        target = final[earlier]
        found = frames.get(target['frame'])
        proof = suppression_proof
        comparison = physical_diff(target, found, replay_pair=True, suppression_verified=proof) if found else {'equal': False, 'differentFields': ['missing_frame'], 'narrowSuppressionFields': []}
        acceptance = validate_replay_output(folder, reference)
        strict_bridge = compare_replay_physics(recording_frames(reference), frames, target['frame'],
                                              identity_verified=verified, suppression_verified=proof)
        bundle['terminalBridge'] = {'identityVerified': verified and acceptance['accepted'] and strict_bridge['accepted'],
                                   'sourceRole': later, 'referenceRole': earlier, 'frame': target['frame'],
                                   'normalNativeEndConfirmed': cr.get('normalNativeEndConfirmed'),
                                   'checksumMismatchCount': cr.get('final', {}).get('checksumMismatchCount'),
                                   'oneXClipVerified': one_x_clip_verified(cr),
                                   'physicallyEqual': comparison['equal'], 'differentFields': comparison['differentFields'],
                                   'ignoredFields': comparison['narrowSuppressionFields'], 'suppressionProofVerified': proof,
                                   'narrowPhysicalValidation': strict_bridge,
                                   'manifestIdentity': identity(folder / 'manifest.json'), 'playerOutputIdentity': identity(folder / 'internal.json'),
                                   'replaySHA256': rp['SHA256']}
    verify_seal(attempt / 'archive-seal.json')
    bundle['source']['historicalBytesUnchanged'] = before == {name: identity(attempt / name) for name in before}
    if not bundle['source']['historicalBytesUnchanged']:
        raise ValueError('historical_bytes_changed_during_readonly_assessment')
    return bundle


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--attempt', required=True)
    parser.add_argument('--cross-replay')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    dest = Path(args.output).resolve()
    dest.relative_to(ROOT / 'research/rounds')
    if not dest.name.startswith(('B-11-terminal-', 'B-11-G03-readonly-reassessment')) or dest.exists():
        raise ValueError('new_distinct_B11_output_required')
    bundle = build_bundle(args.attempt, args.cross_replay)
    result = {'bundle': bundle, 'assessment': evaluate(bundle), 'evaluatorSHA256': sha(__file__)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open('xb') as f:
        f.write((json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode())
    print(json.dumps({'output': str(dest), **result['assessment']}, ensure_ascii=False))


if __name__ == '__main__':
    main()

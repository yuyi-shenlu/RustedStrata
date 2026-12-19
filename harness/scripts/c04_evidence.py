"""Bounded combat differences, static resource terrain and existing capability contracts."""
import argparse
import base64
import collections
import gzip
import json
import struct
import xml.etree.ElementTree as ET
import zlib
from b09_common import ROOT, GAME, MAP, MAP_SHA, atomic, load, local, sha
from c01_postmatch import extract, stream
from query_abilities_v2 import query


def static_terrain():
    path = GAME / MAP
    if sha(path) != MAP_SHA:
        raise ValueError('static_map_identity_changed')
    root = ET.parse(path).getroot()
    width, height = int(root.get('width')), int(root.get('height'))
    tw, th = int(root.get('tilewidth')), int(root.get('tileheight'))
    properties, sources = {}, {path.relative_to(GAME).as_posix(): sha(path)}
    for tileset in root.findall('tileset'):
        first = int(tileset.get('firstgid'))
        if tileset.get('source'):
            ts_path = (GAME / 'assets/tilesets' / tileset.get('source')).resolve()
            ts_path.relative_to((GAME / 'assets/tilesets').resolve())
            ts = ET.parse(ts_path).getroot()
            sources[ts_path.relative_to(GAME).as_posix()] = sha(ts_path)
        else:
            ts = tileset
        for tile in ts.findall('tile'):
            props = {p.get('name'): p.get('value', p.text or '') for p in tile.findall('properties/property')}
            if props:
                properties[first + int(tile.get('id'))] = props
    layers, mines = [], []
    for layer in root.findall('layer'):
        if layer.get('name') not in ['Ground', 'Items']:
            continue
        data = layer.find('data')
        if data.get('encoding') != 'base64':
            raise ValueError('unsupported_terrain_layer_encoding')
        decoded = base64.b64decode(data.text)
        compression = data.get('compression')
        if compression == 'gzip':
            decoded = gzip.decompress(decoded)
        elif compression == 'zlib':
            decoded = zlib.decompress(decoded)
        elif compression:
            raise ValueError('unsupported_terrain_compression')
        gids = struct.unpack('<' + 'I' * (len(decoded)//4), decoded)
        if len(gids) != width * height:
            raise ValueError('terrain_grid_shape_mismatch')
        tile_rows = []
        for index, raw_gid in enumerate(gids):
            gid = raw_gid & 0x1fffffff
            props = properties.get(gid, {})
            if 'res_pool' in props:
                mines.append({'x': (index % width + .5)*tw, 'y': (index // width + .5)*th})
            tile_rows.append({'gid': gid, 'properties': props})
        layers.append({'name': layer.get('name'), 'tiles': tile_rows})
    return {'schema': 'pc115-static-terrain/1', 'certainty': 'CONFIRMED',
            'tileWidth': tw, 'tileHeight': th, 'columns': width, 'rows': height,
            'width': width*tw, 'height': height*th, 'metalSpots': mines, 'layers': layers,
            'sourceSHA256': sources, 'dynamicObjectsIncluded': False,
            'walkabilityByMovementType': {'certainty': 'UNKNOWN', 'reason': 'resource properties are not validated native path grid'},
            'connectivity': {'certainty': 'UNKNOWN', 'reason': 'movement footprint, native pathfinding and dynamic blockers not evaluated'},
            'constructionPlacement': {'certainty': 'UNKNOWN', 'reason': 'resource tile location does not prove legal/current building placement'}}


def capabilities(native_type, actions=None):
    static = query(actor=native_type)
    live = None
    if actions:
        if not all(k in actions for k in ['worldEpoch', 'frame', 'actorId', 'actions']):
            raise ValueError('original_runtime_actions_response_required')
        live = {'worldEpoch': actions['worldEpoch'], 'frame': actions['frame'], 'actorId': actions['actorId'],
                'actions': [{k: row.get(k) for k in ['actionId', 'name', 'available', 'locked', 'cost', 'producedType', 'supported', 'supportReason', 'commandRoute', 'buildType', 'buildTech', 'parameters']} for row in actions['actions']],
                'source': 'caller supplied own authenticated runtime menu; availability only at recorded frame'}
    return {'schema': 'pc115-capability-view/1', 'nativeType': native_type, 'staticApplicability': static,
            'dynamicMenu': live, 'currentExecutableActions': [r for r in live['actions'] if r.get('available') is True and r.get('locked') is False and (r.get('supported') is True or r.get('commandRoute') == 'build')] if live else None,
            'certainty': 'UNKNOWN',
            'conditions': 'availability mirrors supplied menu frame only; route preflight, target visibility, resources and construction placement must still pass native checks',
            'authority': 'original /v1/units/{actorId}/actions checks current actor ownership, tech and resources; static table is navigation only',
            'runtimeMenuAuthenticity': 'caller must obtain response from its own authorized session; offline JSON is not live execution evidence'}


def combat(attempt):
    d = extract(attempt)
    native = load(local(attempt) / 'native/host/internal.json')
    movement = {u['type']: u['movement'] for snap in [native['initial'], native['final']] for u in snap.get('units', [])}
    witnesses = [r['witness'] for r in stream(local(attempt) / 'native/host/state-samples.jsonl')]
    if native.get('finalWitness'):
        witnesses.append(native['finalWitness'])
    players = []
    for p in d['players']:
        previous, changes = {}, []
        prior_targets, targets, deaths, death_ids, trends = {}, [], [], set(), []
        for w in witnesses:
            units = [u for u in w['units'] if u['player'] == p['slot']]
            for u in units:
                if u['dead'] and u['id'] not in death_ids:
                    deaths.append({'unitId': u['id'], 'type': u['type'], 'byMs': w['by'], 'certainty': 'CONFIRMED', 'source': 'native_dead_flag', 'attacker': 'UNKNOWN'})
                    death_ids.add(u['id'])
                ts = [q.get('targetId') for q in u['tasks'] if q.get('kind') == 'attack']
                if u['id'] in prior_targets and ts != prior_targets[u['id']]:
                    targets.append({'unitId': u['id'], 'byMs': w['by'], 'before': prior_targets[u['id']], 'after': ts, 'certainty': 'CONFIRMED', 'scope': 'sampled explicit attack waypoint target; automatic weapon target UNKNOWN'})
                prior_targets[u['id']] = ts
            alive = [u for u in units if not u['dead'] and u['type'] not in ['builder', 'scout'] and movement.get(u['type']) not in [None, 'NONE']]
            if alive:
                trends.append({'byMs': w['by'], 'count': len(alive), 'x': sum(u['x'] for u in alive)/len(alive), 'y': sum(u['y'] for u in alive)/len(alive), 'certainty': 'INFERRED', 'scope': 'native observed mobile types only; changing composition centroid; unknown movement excluded; not matched-unit velocity or proven intent'})
        for row in p['timeline']:
            current = {u['id']: u['taskKinds'] for u in row['units']}
            for uid, tasks in current.items():
                if uid in previous and tasks != previous[uid]:
                    changes.append({'unitId': uid, 'byMs': row['gameTimeMs'], 'certainty': 'CONFIRMED',
                                    'before': previous[uid], 'after': tasks, 'cause': 'UNKNOWN'})
            previous = current
        players.append({'entrant': p['entrant'], 'slot': p['slot'], 'stateChanges': p['events'],
                        'waypointKindChanges': changes,
                        'damageEffectConfirmation': 'net HP decrease CONFIRMED; exclusive source/request attribution UNKNOWN',
                        'deathEvents': deaths, 'completeDeathCount': 'UNKNOWN: native dead flags are sampled, many deaths can occur between samples',
                        'explicitAttackWaypointTargetChanges': targets, 'forceCentroidTrend': trends,
                        'buildingDamage': [e for e in p['events'] if e['kind'] == 'NET_HP_DECREASE' and (e['type'] == 'commandCenter' or 'factory' in e['type'].lower() or e['type'].startswith('extractor'))]})
    return {'schema': 'pc115-combat-evidence/1', 'gameId': d['gameId'], 'players': players,
            'sourceSealSHA256': d['provenance']['sealSHA256'], 'visibility': 'ORGANIZER_PRIVATE_POSTMATCH',
            'attackTargetChanges': {'certainty': 'UNKNOWN', 'reason': 'task kind alone does not identify native automatic retargeting'}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['terrain', 'capabilities', 'combat'])
    p.add_argument('--native-type')
    p.add_argument('--actions')
    p.add_argument('--attempt')
    p.add_argument('--out', required=True)
    a = p.parse_args()
    dest = local(a.out)
    if dest.exists():
        raise ValueError('existing_evidence_preserved')
    result = static_terrain() if a.command == 'terrain' else capabilities(a.native_type, load(a.actions) if a.actions else None) if a.command == 'capabilities' else combat(a.attempt)
    atomic(dest, result)
    print(json.dumps({'output': str(dest), 'schema': result['schema']}))


if __name__ == '__main__':
    main()

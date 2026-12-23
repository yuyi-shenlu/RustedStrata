import json, glob, collections
ds = sorted(glob.glob('/root/rw/out_reply_1/*'))
shown = 0
for d in ds[:20]:
    try:
        q = json.load(open(d + '/quality.json'))
        if not q.get('ok'):
            continue
        types = collections.Counter(); first = {}
        for l in open(d + '/snapshots.ndjson', errors='replace'):
            o = json.loads(l); t = o.get('type'); types[t] += 1
            if t not in first: first[t] = o
        print('DIR', d.split('/')[-1], 'types', dict(types))
        for t, o in first.items():
            if t == 'snapshot':
                print('SNAP keys', list(o.keys()))
                for k, v in o.items():
                    s = json.dumps(v, ensure_ascii=False)
                    print(' ', k, '=', s[:300])
                break
        shown += 1
        if shown >= 2: break
    except Exception as e:
        print('err', e)
print('done shown', shown)

import tarfile, json, os, glob
os.chdir('/root/rw')
for arc in ['rw_capture_20261201.tar.gz', 'server_capture_data.tar.gz', 'personal_capture_data.tar.gz', 'home_full_data.tar.gz']:
    try:
        tf = tarfile.open(arc, 'r|gz')
        got = 0
        for m in tf:
            if m.name.endswith('capture_meta.json') and got < 1:
                d = json.load(tf.extractfile(m))
                print(arc, 'META', json.dumps(d, ensure_ascii=False)[:450], 'replay_exists', os.path.isfile(d.get('replay', '')))
                got += 1
            if got >= 1 and m.name.endswith('quality.json'):
                q = json.load(tf.extractfile(m))
                print('  QUALITY', json.dumps(q, ensure_ascii=False)[:300])
                break
    except Exception as e:
        print(arc, 'ERR', type(e).__name__, str(e)[:100])

d0 = sorted(glob.glob('/root/rw/out5x/*'))[0]
print('OUT5X_META', open(d0 + '/capture_meta.json', encoding='utf-8').read()[:450])
print('OUT5X_FILES', os.listdir(d0))
d1 = sorted(glob.glob('/root/rw/out_reply_1/*'))[0]
print('OUT_REPLY_FILES', os.listdir(d1))
print('CHECKSUM', open(d1 + '/checksum.json', encoding='utf-8').read()[:300])

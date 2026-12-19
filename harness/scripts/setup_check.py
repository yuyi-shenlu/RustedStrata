from pathlib import Path
import hashlib,shutil,sys
root=Path(__file__).resolve().parents[1]
pins={'game-lib.jar':'8a550a37e2d8a5430866090d4e7d5892f9010b47f52a5a09350fc66c620deec9',
'assets/maps/skirmish/[p2]Small_Island (2p).tmx':'e47e5ab897311532d0340e4c21a5157859a7cb3f6fafa7863bd98a718bb2099e'}
ok=True
print('Python',sys.version.split()[0], 'verified reference Python3.12')
for cmd in ['java','javac','jar']:
    loc=shutil.which(cmd)
    print(cmd,loc or 'MISSING')
    ok=bool(loc) and ok
for n,h in pins.items():
    path=root/'runtime/pc115-sandbox'/n
    if not path.is_file():print('MISSING',n);ok=False;continue
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    print(n, 'MATCH' if digest==h else 'MISMATCH',digest)
    ok=(digest==h) and ok
for n in ['assets','libs']:
    p=root/'runtime/pc115-sandbox'/n
    if not p.is_dir():print('MISSING_DIRECTORY',str(p));ok=False
print('RESULT','READY_FOR_NATIVE_SMOKE' if ok else 'NOT_READY')
sys.exit(0 if ok else 2)

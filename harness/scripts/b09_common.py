"""Competition persistence and identity; no game-world access."""
import contextlib,datetime,gzip,hashlib,json,os,re,time,uuid
from pathlib import Path
from b05_run import ROOT,GAME,ROUND,SOURCES,EXPORTS,JAR_SHA,sha

MAP='assets/maps/skirmish/[p2]Small_Island (2p).tmx'
MAP_SHA='e47e5ab897311532d0340e4c21a5157859a7cb3f6fafa7863bd98a718bb2099e'
JAVA=SOURCES+['NativeAgentApi.java','NativeAgentRequestStore.java','B08NetworkRuntime.java','B09NetworkRuntime.java','B08NetworkObserverAgent.java','NativeNetworkAttribution.java']
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf8')
def fingerprint(obj):return hashlib.sha256(canonical(obj)).hexdigest()
def atomic(p,obj):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);temp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.pending')
 with temp.open('xb')as f:f.write(json.dumps(obj,ensure_ascii=False,indent=2).encode('utf8')+b'\n');f.flush();os.fsync(f.fileno())
 for attempt in range(12):
  try:os.replace(temp,p);return
  except PermissionError:
   if attempt==11:raise
   time.sleep(.002)
def safe_name(s):
 if not isinstance(s,str)or not re.fullmatch('[A-Za-z0-9_-]{1,80}',s):raise ValueError('invalid_identifier')
 return s
def local(p):
 p=Path(p).resolve();p.relative_to(ROOT.resolve());return p
def logical(p):
 p=Path(p)
 return p.read_bytes()if p.exists()else gzip.decompress(p.with_name(p.name+'.gz').read_bytes())
def rows(p):
 for line in logical(p).splitlines():
  if line.strip():yield json.loads(line)
@contextlib.contextmanager
def exclusive(name):
 p=ROOT/'tmp/b09/locks'/(safe_name(name)+'.lock');p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('a+b')as f:
  if f.tell()==0:f.write(b'0');f.flush()
  f.seek(0)
  if os.name=='nt':
   import msvcrt
   msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
  else:
   import fcntl
   fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  try:yield
  finally:
   f.seek(0)
   if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(f,fcntl.LOCK_UN)

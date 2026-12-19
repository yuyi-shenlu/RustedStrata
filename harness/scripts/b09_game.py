"""One isolated competition attempt, using unchanged B08 native execution and public Agents."""
import argparse,os,secrets,shutil,socket,subprocess,sys,time,uuid,zipfile,hashlib
from b09_common import *
from b05_run import wait_file

def read_ready(path,process,seconds=50):
 # 文件出现不代表原生写入完成。
 deadline=time.monotonic()+seconds;retries=0
 while time.monotonic()<deadline:
  if process.poll()is not None:raise RuntimeError('game_process_exited_before_complete_ready')
  try:
   value=load(path)
   if not isinstance(value,dict)or not {'url','worldEpoch','playerId','serverPid'}.issubset(value):raise ValueError('incomplete_ready_fields')
   return value,retries
  except(OSError,ValueError,UnicodeError):retries+=1;time.sleep(.01)
 raise RuntimeError('native_ready_json_wait_expired')

def run(attempt,spec,client='agent',inject=None):
 attempt=local(attempt);attempt.mkdir(parents=True,exist_ok=False)
 rid=safe_name(spec['runId']);work=ROOT/'tmp/b09'/rid;build=ROOT/'build/b09'/rid
 work.mkdir(parents=True,exist_ok=False);build.mkdir(parents=True,exist_ok=False)
 side=work/'trusted-sideband';side.mkdir();native_dir=attempt/'native';native_dir.mkdir()
 flags={'creationflags':subprocess.CREATE_NO_WINDOW}if os.name=='nt'else{}
 tokens=[secrets.token_urlsafe(32),secrets.token_urlsafe(32)];native={};agents={};handles=[]
 config=spec['config'];epoch=str(uuid.uuid4())
 with socket.socket()as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 sources=JAVA+['b06_agent.py','b08_client.py','b09_common.py','b09_game.py']
 manifest={'schema':'b09-native-attempt/1','matchId':spec['matchId'],'gameId':spec['gameId'],'attemptId':spec['attemptId'],'runId':rid,'worldEpoch':epoch,'nativePort':port,'startedAt':now(),'assignment':spec['assignment'],'config':config,'configSHA256':fingerprint(config),'sourceSHA256':{'scripts/'+n:sha(ROOT/'scripts'/n)for n in sources},'jarBefore':sha(GAME/'game-lib.jar'),'mapSHA256':sha(GAME/MAP),'processes':{},'phases':[],'faultInjection':inject,'failure':None}
 def phase(name):
  manifest['phases'].append({'phase':name,'at':now()});atomic(attempt/'run-state.json',manifest)
 def log_handle(path):
  f=path.open('wb');handles.append(f);return f
 def stop_owned(reason):
  for role,proc in native.items():
   if proc.poll()is None:(work/role/'stop.signal').write_text(reason)
 phase('CREATING')
 try:
  if manifest['jarBefore']!=JAR_SHA or manifest['mapSHA256']!=MAP_SHA:raise RuntimeError('frozen_input_mismatch')
  cp=str(GAME/'game-lib.jar')+':'+str(GAME/'libs/*')
  subprocess.run(['javac',*EXPORTS,'-encoding','UTF-8','-cp',cp,'-d',str(build),*[str(ROOT/'scripts'/n)for n in JAVA]],stdout=log_handle(attempt/'compile.log'),stderr=subprocess.STDOUT,check=True,**flags)
  (build/'agent.mf').write_text('Manifest-Version: 1.0\nPremain-Class: B08NetworkObserverAgent\n\n',encoding='ascii')
  subprocess.run(['jar','cfm',str(build/'agent.jar'),str(build/'agent.mf'),'-C',str(build),'B08NetworkObserverAgent.class'],capture_output=True,check=True,**flags)
  pins=work/'class-pins.properties'
  with zipfile.ZipFile(GAME/'game-lib.jar')as z:pins.write_text(''.join(n+'='+hashlib.sha256(z.read('com/corrodinggames/rts/gameFramework/j/'+n+'.class')).hexdigest()+'\n'for n in ['ad','as','e','d']),encoding='ascii')
  host_slot=spec['assignment']['host']['slot']
  for role in ['host','join']:
   cwd=ROOT/'runtime/b09'/rid/role;cwd.mkdir(parents=True,exist_ok=False)
   rd=native_dir/role;rd.mkdir();rw=work/role;rw.mkdir()
   shutil.copyfile(GAME/'game-lib.jar',cwd/'game-lib.jar')
   for name in ['assets','libs']:shutil.copytree(GAME/name,cwd/name)
   env=dict(os.environ,B05_TOKEN=tokens[0],B05_TOKEN1=tokens[1],DISPLAY=':1')
   cmd=['java',*EXPORTS,'-Djava.awt.headless=false','-Dfile.encoding=UTF-8',f'-Db06.schema={ROOT}/schemas/agent-api-0.2.0.json',f'-Db07.networkPort={port}',f'-Db08.sideband={side}',f'-Db08.classPins={pins}',f'-Db07.worldEpoch={epoch}',f'-Db07.swap={str(host_slot==1).lower()}',f'-Db07.gameMs={config["safetyGameMs"]}',f'-Db07.wallSeconds={config["safetyWallSeconds"]}',f'-Db07.outerRateMultiplier={config["outerRateMultiplier"]}',f'-Db08.closeGraceMs={3000 if inject else 1500}',f'-javaagent:{build}/agent.jar',f'-Db02.agent.audit={rd}/agent.jsonl','-cp',str(build)+':'+str(cwd/'game-lib.jar')+':'+str(cwd/'libs/*'),'B09NetworkRuntime',role,str(rw),str(rd/'internal.json')]
   if getattr(a,'remote_host',None): cmd.append('-Db07.remoteHost='+a.remote_host)
   proc=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=log_handle(rd/'native.log'),stderr=subprocess.STDOUT,**flags);native[role]=proc
   manifest['processes'][role]={'pid':str(proc.pid),'cwd':str(cwd),'command':cmd,**spec['assignment'][role]};phase('WAITING_FOR_BOTH_READY')
   if role=='host':wait_file(rw/'listen.ready',proc)
   else:(work/'host/start-lobby.signal').write_text('competition native admission')
  ready={};manifest['readyReadRetries']={}
  for role,proc in native.items():ready[role],manifest['readyReadRetries'][role]=read_ready(work/role/'ready.json',proc,50)
  if any(int(ready[r]['playerId'])!=spec['assignment'][r]['slot']for r in ready):raise RuntimeError('native_slot_assignment_mismatch')
  manifest['ready']=ready
  for role,info in ready.items():
   entrant=spec['assignment'][role]['entrant'];script=ROOT/spec['entrants'][entrant]['script'] if client=='agent'else ROOT/'scripts/b08_client.py'
   env={k:v for k,v in os.environ.items()if not k.startswith(('B05_TOKEN','B06_','B08_'))}
   env.update(B05_URL=info['url'],B05_TOKEN=tokens[int(info['playerId'])],B06_CLIENT_WALL=str(config['safetyWallSeconds']+30),B08_MODE='attribution',B07_PEER_URL=ready['join'if role=='host'else'host']['url'])
   proc=subprocess.Popen([sys.executable,str(script),'--out',str(native_dir/role/'public'),'--ready',str(work/role/'agent.ready')],env=env,stdout=log_handle(native_dir/role/'client.log'),stderr=subprocess.STDOUT,**flags);agents[role]=proc
   manifest['processes'][role]['agent']={'pid':str(proc.pid),'entrant':entrant,'script':str(script),'SHA256':sha(script)}
  for role in agents:wait_file(work/role/'agent.ready',native[role],25)
  for role in native:(work/role/'start.signal').write_text('competition both original peers and Agents admitted')
  phase('RUNNING');began=time.monotonic();injected=False;dead_since={}
  while any(p.poll()is None for p in native.values()):
   for role,proc in agents.items():
    if proc.poll()is not None and native[role].poll()is None and not(work/role/'closed.signal').exists():
     dead_since.setdefault(role,time.monotonic())
     if client=='agent'and time.monotonic()-dead_since[role]>1 and manifest['failure']is None:manifest['failure']={'kind':'AGENT_FAILURE','role':role,'exit':proc.returncode};stop_owned('agent exited before native world closed')
   if inject and not injected:
    progress=[load(work/r/'progress.json')for r in native if(work/r/'progress.json').exists()]
    if progress and min(p['gameTimeMs']for p in progress)>=inject.get('afterMs',10000):
     role=inject['role'];injected=True;manifest['injectedAt']={'at':now(),'states':progress}
     if inject['kind']=='agent_exit':
      agents[role].terminate();agents[role].wait(timeout=5);manifest['failure']={'kind':'AGENT_FAILURE','role':role,'injected':True};stop_owned('controlled Agent process exit experiment')
     else:(work/role/'disconnect.signal').write_text('competition real native disconnect test')
     phase('FAULT_INJECTED')
   if time.monotonic()-began>config['safetyWallSeconds']+25:
    manifest['failure']={'kind':'GAME_PROCESS_FAILURE','reason':'runner_wall_watchdog'};stop_owned('runner watchdog');break
   time.sleep(.01)
  for role,proc in native.items():proc.wait(timeout=10)
  for role,proc in agents.items():
   try:proc.wait(timeout=10)
   except subprocess.TimeoutExpired:proc.terminate();proc.wait();manifest.setdefault('agentShutdownTimeouts',[]).append(role)
 except Exception as ex:
  manifest['failure']=manifest['failure']or{'kind':'GAME_PROCESS_FAILURE','reason':type(ex).__name__};manifest['runnerError']=type(ex).__name__+':'+str(ex)
 finally:
  stop_owned('competition runner cleanup')
  for role,proc in native.items():
   if proc.poll()is None:
    try:proc.wait(timeout=8)
    except subprocess.TimeoutExpired:proc.terminate();proc.wait();manifest.setdefault('forcedNativeCleanup',[]).append(role)
   manifest['processes'][role]['exit']=proc.returncode
  for role,proc in agents.items():
   if proc.poll()is None:proc.terminate();proc.wait()
   manifest['processes'][role]['agent']['exit']=proc.returncode
  for f in handles:f.close()
  for role in native:
   for src,name in [(work/role/'history/events.jsonl','events.jsonl'),(work/role/'engine-jobs.jsonl','engine-jobs.jsonl')]:
    if src.exists():shutil.copyfile(src,native_dir/role/name)
   ip=native_dir/role/'internal.json'
   if ip.exists():
    r=load(ip);rp=r.get('replay',{}).get('path')
    if rp:manifest['processes'][role]['replay']={'path':rp,'SHA256':sha(rp),'bytes':Path(rp).stat().st_size,'nativeClosed':r['replay']['closed']}
  manifest['sourceSHA256After']={n:sha(ROOT/n)for n in manifest['sourceSHA256']};manifest['sourceWindowStable']=manifest['sourceSHA256']==manifest['sourceSHA256After'];manifest['jarAfter']=sha(GAME/'game-lib.jar');manifest['endedAt']=now();manifest['agentJarSHA256']=sha(build/'agent.jar')if(build/'agent.jar').exists()else None
  phase('NATIVE_PROCESSES_CLOSED')
  manifest['artifactsSHA256']={str(f.relative_to(attempt)).replace('\\','/'):sha(f)for f in attempt.rglob('*')if f.is_file()and f.name not in ['manifest.json','run-state.json']}
  for f in attempt.rglob('*'):
   if f.is_file()and any(t.encode()in f.read_bytes()for t in tokens):raise RuntimeError('credential_leak_detected')
  atomic(attempt/'manifest.json',manifest)
 return manifest

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--spec',required=True);p.add_argument('--attempt-dir',required=True);p.add_argument('--client',choices=['agent','probe'],default='agent');p.add_argument('--inject',choices=['agent_exit','network_disconnect']);p.add_argument('--inject-role',choices=['host','join'],default='join');a=p.parse_args()
 m=run(a.attempt_dir,load(a.spec),a.client,{'kind':a.inject,'role':a.inject_role,'afterMs':10000}if a.inject else None);print(json.dumps({'runId':m['runId'],'failure':m['failure']}));raise SystemExit(0 if m['failure']is None else 2)

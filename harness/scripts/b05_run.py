"""Launch an isolated game JVM and separate Python Agent; credentials never leave process memory."""
from pathlib import Path
import argparse,datetime,hashlib,json,os,re,secrets,subprocess,sys,time

ROOT=Path(__file__).resolve().parents[1]
GAME=ROOT/'runtime/pc115-sandbox';ROUND=ROOT/'research/rounds'
JAR_SHA='8a550a37e2d8a5430866090d4e7d5892f9010b47f52a5a09350fc66c620deec9'
EXPORTS=['--add-exports','java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED','--add-exports','java.base/jdk.internal.org.objectweb.asm.commons=ALL-UNNAMED']
SOURCES=['A02ActionProbe.java','A03NativeProbe.java','NativeCommandChannel.java','B01NativeCommandProbe.java','B02NativeObserverAgent.java','B02LifecycleProbe.java','B03NativeObserverAgent.java','B04NativeObserverAgent.java','NativeEngineTrace.java','NativeFullEngineObservation.java','NativeObserverHistory.java','NativeCommandLifecycleHooks.java','NativeCommandLifecycleObserver.java','B03ActionProbe.java','NativeFullEngineSession.java','B04EngineProbe.java','B04IntegrationProbe.java','NativeActionChannel.java',
 'NativeAgentJson.java','NativeAgentProtocol.java','NativeAgentDispatcher.java','NativePlayerProjection.java','NativeAgentHttpService.java','B05AgentServer.java','B05JsonProbe.java','B05SafetyProbe.java']
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def wait_file(path,process,seconds=40):
 deadline=time.monotonic()+seconds
 while time.monotonic()<deadline:
  if path.exists():return
  if process.poll()is not None:raise RuntimeError('game_process_exited_before_signal')
  time.sleep(.05)
 raise RuntimeError('signal_wait_expired')
def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run-id',default=datetime.datetime.now().strftime('%Y%m%d-%H%M%S'));parser.add_argument('--frames',type=int,default=120000);parser.add_argument('--pace-ms',type=int,default=1);parser.add_argument('--queue-capacity',type=int,default=128);parser.add_argument('--load-count',type=int,default=100);parser.add_argument('--transport-probe',action='store_true')
 args=parser.parse_args();rid=args.run_id
 if not re.fullmatch('[A-Za-z0-9_-]+',rid):raise SystemExit('invalid_run_id')
 prefix='B-05-'+rid
 if list(ROUND.glob(prefix+'*')):raise SystemExit('refusing_to_overwrite_evidence')
 build=ROOT/'build/b05'/rid;work=ROOT/'tmp/b05'/rid;build.mkdir(parents=True,exist_ok=True);work.mkdir(parents=True,exist_ok=True)
 manifest={'runId':rid,'startedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'jarBefore':sha(GAME/'game-lib.jar'),'sourceSHA256':{f'scripts/{n}':sha(ROOT/'scripts'/n)for n in SOURCES+['b05_client.py','b05_transport_probe.py','b05_run.py']},'scope':'separate JVM/Python processes; original outer loop; offline native replay recording; loopback-only; no networking match/E4','conditions':vars(args)}
 if manifest['jarBefore']!=JAR_SHA:raise SystemExit('frozen_jar_mismatch')
 cp=str(GAME/'game-lib.jar')+':'+str(GAME/'libs/*');native=None;tokens=[secrets.token_urlsafe(32),secrets.token_urlsafe(32)]
 try:
  with (work/'compile.log').open('wb')as log:subprocess.run(['javac',*EXPORTS,'-encoding','UTF-8','-cp',cp,'-d',str(build),*[str(ROOT/'scripts'/n)for n in SOURCES]],stdout=log,stderr=subprocess.STDOUT,check=True)
  (build/'agent.mf').write_text('Manifest-Version: 1.0\nPremain-Class: B04NativeObserverAgent\n\n',encoding='ascii')
  subprocess.run(['jar','cfm',str(build/'agent.jar'),str(build/'agent.mf'),'-C',str(build),'B04NativeObserverAgent.class'],check=True,capture_output=True)
  subprocess.run(['java','-cp',str(build),'B05JsonProbe',str(ROUND/(prefix+'-json-probe.json'))],check=True,capture_output=True)
  with (work/'safety.log').open('wb')as log:
   subprocess.run(['java',*EXPORTS,'-Djava.awt.headless=true','-Dfile.encoding=UTF-8',f'-javaagent:../../build/b05/{rid}/agent.jar',f'-Db02.agent.audit=../../research/rounds/{prefix}.safety-agent.jsonl','-cp',str(build)+';'+cp,'B05SafetyProbe',str(ROUND/(prefix+'-safety.json')),str(work/'safety/history')],cwd=GAME,stdout=log,stderr=subprocess.STDOUT,timeout=30,check=True)
  env=dict(os.environ,PYTHONUTF8='1',B05_TOKEN=tokens[0],B05_TOKEN1=tokens[1]);ready=work/'ready.json';internal=ROUND/(prefix+'-internal.json');public=ROUND/(prefix+'-public.json');closed=ROUND/(prefix+'-closed.json')
  command=['java',*EXPORTS,'-Djava.awt.headless=true','-Dfile.encoding=UTF-8',f'-Db04.paceNanos={args.pace_ms*1000000}',f'-Db05.maxOuterCalls={args.frames}',f'-Db05.queueCapacity={args.queue_capacity}',f'-javaagent:../../build/b05/{rid}/agent.jar',f'-Db02.agent.audit=../../research/rounds/{prefix}.agent.jsonl','-cp',str(build)+';'+cp,'B05AgentServer',str(internal),str(ready),str(work)]
  with (work/'server.log').open('wb')as serverlog:
   native=subprocess.Popen(command,cwd=GAME,env=env,stdout=serverlog,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt'else 0)
   manifest['gamePid']=str(native.pid);wait_file(ready,native);info=json.loads(ready.read_text(encoding='utf8'));env['B05_URL']=info['url']
   if args.transport_probe:
    with (work/'transport-client.log').open('wb')as log:
     probe=subprocess.Popen([sys.executable,str(ROOT/'scripts/b05_transport_probe.py'),'--output',str(ROUND/(prefix+'-transport.json')),'--control-dir',str(work)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt'else 0)
     wait_file(work/'probe-ready.signal',native,15);(work/'hold-input.signal').write_text('trusted_boundary_hold\n',encoding='ascii');wait_file(work/'hold-ack',native,5);(work/'probe-paused.ready').write_text('input_boundary_held\n',encoding='ascii')
     wait_file(work/'probe-release.signal',native,15);(work/'hold-input.signal').unlink();manifest['transportClientExit']=probe.wait(timeout=25)
   with (work/'client.log').open('wb')as log:
    client=subprocess.run([sys.executable,str(ROOT/'scripts/b05_client.py'),'--output',str(public),'--hidden-id','1','--load-count',str(args.load_count)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=95)
   manifest['clientExit']=client.returncode;(work/'stop.signal').write_text('trusted_runner_stop\n',encoding='utf8');wait_file(work/'closed.ready',native,15)
   with (work/'closed-client.log').open('wb')as log:
    result=subprocess.run([sys.executable,str(ROOT/'scripts/b05_client.py'),'--closed-check','--output',str(closed)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=10)
   manifest['closedClientExit']=result.returncode;manifest['gameExit']=native.wait(timeout=15)
 except Exception as e:
  manifest['runnerError']=type(e).__name__
  if native is not None and native.poll()is None:
   (work/'stop.signal').write_text('trusted_runner_error_stop\n',encoding='utf8')
   try:native.wait(timeout=8)
   except subprocess.TimeoutExpired:native.terminate();native.wait(timeout=5)
 finally:
  manifest['jarAfter']=sha(GAME/'game-lib.jar');manifest['endedAt']=datetime.datetime.now(datetime.timezone.utc).isoformat();manifest['artifactsSHA256']={p.name:sha(p)for p in ROUND.glob(prefix+'*')if p.is_file()};manifest['javaVersion']=subprocess.run(['java','-version'],capture_output=True,text=True).stderr.strip()
  ip=ROUND/(prefix+'-internal.json')
  if ip.exists():
   data=json.loads(ip.read_text(encoding='utf8'))
   if 'nativeReplay'in data:
    replay=Path(data['nativeReplay']['path']);manifest['nativeReplay']={'path':str(replay),'SHA256':sha(replay),'bytes':replay.stat().st_size}
  encoded=json.dumps(manifest,ensure_ascii=False,indent=2)
  for p in ROUND.glob(prefix+'*'):
   if p.is_file()and any(t.encode()in p.read_bytes()for t in tokens):raise RuntimeError('credential_evidence_guard')
  if any(t in encoded for t in tokens):raise RuntimeError('credential_manifest_guard')
  (ROUND/(prefix+'-manifest.json')).write_text(encoded+'\n',encoding='utf8',newline='')
 print(json.dumps({k:v for k,v in manifest.items()if k in ['runId','clientExit','closedClientExit','gameExit','transportClientExit','runnerError']},ensure_ascii=False));return bool(manifest.get('runnerError')or any(manifest.get(k,1)!=0 for k in ['clientExit','closedClientExit','gameExit'])or manifest.get('transportClientExit',0)!=0 or manifest['jarAfter']!=JAR_SHA)
if __name__=='__main__':sys.exit(main())

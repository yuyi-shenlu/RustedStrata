"""Load an existing workspace experiment replay with the original PC replay reader."""
import argparse,datetime,gzip,hashlib,json,os,re,shutil,subprocess
from pathlib import Path
from b05_run import ROOT,GAME,ROUND,SOURCES,EXPORTS,sha,JAR_SHA

def storage_path(path):
    if path.is_file():return path
    for suffix in ['.gz','.gzip']:
        compressed=path.with_name(path.name+suffix)
        if compressed.is_file():return compressed
    raise FileNotFoundError(path)

def logical_open(path):
    stored=storage_path(path)
    return stored.open('rb')if stored==path else gzip.open(stored,'rb')

def logical_sha(path):
    digest=hashlib.sha256()
    with logical_open(path)as stream:
        for chunk in iter(lambda:stream.read(65536),b''):digest.update(chunk)
    return digest.hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);p.add_argument('--replay',type=Path,required=True);p.add_argument('--limit-frames',type=int,default=100000);p.add_argument('--wall-seconds',type=int,default=180);p.add_argument('--realtime-seconds',type=int,default=5);p.add_argument('--recording',type=Path);a=p.parse_args()
    if not re.fullmatch('[A-Za-z0-9_-]+',a.run_id):raise SystemExit('invalid_id')
    source=a.replay.resolve();source.relative_to(ROOT)
    dest=ROUND/('B-08-replay-'+a.run_id);dest.mkdir(exist_ok=False)
    build=ROOT/'build/b08'/('replay-'+a.run_id);build.mkdir(parents=True,exist_ok=False)
    cwd=ROOT/'runtime/b08'/('replay-'+a.run_id);cwd.mkdir(parents=True,exist_ok=False)
    sources=SOURCES+['NativeAgentApi.java','NativeAgentRequestStore.java','B07ReplayProbe.java']
    manifest={'runId':a.run_id,'startedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'input':{'path':str(source),'SHA256Before':sha(source),'bytes':source.stat().st_size},'conditions':{k:str(v)if isinstance(v,Path)else v for k,v in vars(a).items()},'sourceSHA256':{f'scripts/{n}':sha(ROOT/'scripts'/n)for n in sources+['b08_replay_run.py']},'jarBefore':sha(GAME/'game-lib.jar'),'scope':'native replay loader and outer loop; no manual command playback; headless; GUI unverified'}
    assert manifest['jarBefore']==JAR_SHA
    original=None;witness_frames=[]
    if a.recording:
        original=json.loads(a.recording.read_text(encoding='utf-8-sig'));manifest['recording']={'path':str(a.recording.resolve()),'SHA256':sha(a.recording)}
        if'finalWitness'in original:witness_frames=[original['finalWitness']['frame']]
        if'sampleFile'in original:
            sample_file=a.recording.parent/original['sampleFile'];stored=storage_path(sample_file);manifest['recording']['sampleFile']={'path':str(sample_file.resolve()),'SHA256':logical_sha(sample_file),'storagePath':str(stored.resolve()),'storageSHA256':sha(stored),'storageEncoding':'plain'if stored==sample_file else'gzip'}
    flags={'creationflags':subprocess.CREATE_NO_WINDOW}if os.name=='nt'else{}
    try:
        shutil.copyfile(GAME/'game-lib.jar',cwd/'game-lib.jar');shutil.copytree(GAME/'assets',cwd/'assets');shutil.copytree(GAME/'libs',cwd/'libs')
        cp=str(cwd/'game-lib.jar')+';'+str(cwd/'libs/*')
        with(dest/'compile.log').open('wb')as log:subprocess.run(['javac',*EXPORTS,'-encoding','UTF-8','-cp',cp,'-d',str(build),*[str(ROOT/'scripts'/n)for n in sources]],stdout=log,stderr=subprocess.STDOUT,check=True)
        (build/'agent.mf').write_text('Manifest-Version: 1.0\nPremain-Class: B04NativeObserverAgent\n\n',encoding='ascii')
        subprocess.run(['jar','cfm',str(build/'agent.jar'),str(build/'agent.mf'),'-C',str(build),'B04NativeObserverAgent.class'],check=True,capture_output=True)
        cmd=['java',*EXPORTS,'-Djava.awt.headless=true','-Dfile.encoding=UTF-8',f'-Db07.replayRealtimeSeconds={a.realtime_seconds}',f'-Db07.replayWallSeconds={a.wall_seconds}',f'-Db07.replayWitnessFrames={",".join(map(str,witness_frames))}',f'-javaagent:{build}/agent.jar',f'-Db02.agent.audit={dest}/agent.jsonl','-cp',str(build)+';'+cp,'B07ReplayProbe',str(source),str(dest/'internal.json'),str(a.limit_frames)]
        manifest['command']=cmd;manifest['cwd']=str(cwd)
        with(dest/'native.log').open('wb')as log:manifest['exit']=subprocess.run(cmd,cwd=cwd,stdout=log,stderr=subprocess.STDOUT,timeout=a.wall_seconds+45,**flags).returncode
        if a.recording and(dest/'internal.json').exists():
            observed={row['witness']['frame']:row['witness']for row in map(json.loads,(dest/'internal.json.samples.jsonl').read_text(encoding='utf-8-sig').splitlines())}
            if'sampleFile'in original:
                with logical_open(a.recording.parent/original['sampleFile'])as rows:reference={row['witness']['frame']:row['witness']for row in map(json.loads,rows)if'witness'in row}
            else:reference={row['witness']['frame']:row['witness']for row in original.get('samples',[])if'witness'in row}
            if'finalWitness'in original:reference[original['finalWitness']['frame']]=original['finalWitness']
            result=json.loads((dest/'internal.json').read_text(encoding='utf-8-sig'));observed[result['finalWitness']['frame']]=result['finalWitness']
            frames=sorted(reference.keys()&observed.keys());comparison={'reference':str(a.recording.resolve()),'referenceSHA256':sha(a.recording),'commonFrames':frames,'equalFrames':[f for f in frames if reference[f]==observed[f]],'differentFrames':[f for f in frames if reference[f]!=observed[f]],'terminalFrame':original.get('finalWitness',{}).get('frame'),'terminalWitnessEqual':reference.get(witness_frames[0])==observed.get(witness_frames[0])if witness_frames else None,'referenceNaturalResult':original.get('naturalResult'),'nativeLossAtTerminal':observed.get(witness_frames[0],{}).get('eligibleLoss')if witness_frames else None,'scope':'same native frame; ids/type/player/position/HP/build/dead/tasks/credits/eligibleLoss; internal diagnostics'}
            (dest/'witness-comparison.json').write_text(json.dumps(comparison,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    except Exception as ex:manifest['runnerError']=type(ex).__name__+':'+str(ex)
    finally:
        manifest['inputSHA256After']=sha(source);manifest['jarAfter']=sha(GAME/'game-lib.jar');manifest['runtimeJarSHA256']=sha(cwd/'game-lib.jar');manifest['sourceSHA256After']={f'scripts/{n}':sha(ROOT/'scripts'/n)for n in sources+['b08_replay_run.py']};manifest['endedAt']=datetime.datetime.now(datetime.timezone.utc).isoformat();manifest['artifactsSHA256']={str(f.relative_to(dest)):sha(f)for f in dest.rglob('*')if f.is_file()}
        (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:manifest.get(k)for k in ['runId','exit','runnerError']}))
if __name__=='__main__':main()

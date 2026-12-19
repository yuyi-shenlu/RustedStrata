"""Read-only independent live adjudication and replay verification. Never issues game commands."""
import argparse,subprocess,sys
from b09_common import *

def decide_live(host,join,assignment,failure=None,sync=None):
 out={'terminalReason':'UNRESOLVED','naturalWinner':None,'scoreEligible':False,'hostNativeResult':host.get('naturalResult'),'joinNativeResult':join.get('naturalResult'),'limitations':[]}
 if failure:out['terminalReason']=failure['kind'];return out
 reasons={host.get('endReason'),join.get('endReason')}
 if any(x and('CONNECTION_LOST'in x or 'DISCONNECT'in x or 'RESYNC'in x)for x in reasons):out['terminalReason']='NETWORK_FAILURE';return out
 if any(x=='error'for x in [host.get('status'),join.get('status')]):out['terminalReason']='GAME_PROCESS_FAILURE';return out
 results=[host.get('naturalResult'),join.get('naturalResult')]
 if set(results)=={'LOCAL_NATIVE_VICTORY','LOCAL_NATIVE_DEFEAT'}and reasons=={'NATIVE_TERMINAL'}:
  candidates=[assignment[role]['entrant']for role,r in [('host',host),('join',join)]if r['naturalResult']=='LOCAL_NATIVE_VICTORY']
  flags=all(r.get('nativeFlags',{}).get('dq')==(r['naturalResult']=='LOCAL_NATIVE_VICTORY')and r.get('nativeFlags',{}).get('dt')==(r['naturalResult']=='LOCAL_NATIVE_DEFEAT')for r in [host,join])
  if not flags or not sync or not sync.get('commonFrames')or not sync.get('commonChecksumGenerations')or sync['witnessDifferences']or sync['checksumDifferences']or not sync.get('terminalWitnessComparable')or not sync.get('terminalWitnessEqual'):out['terminalReason']='RESULT_DISPUTED';out['limitations'].append('missing_or_conflicting_common_and_terminal_evidence');return out
  player_flags=[r.get('nativeFlags',{}).get('p'+str(p),[])for r in [host,join]for p in [0,1]]
  if any(len(f)<4 or f[3]is not False for f in player_flags):out['terminalReason']='RESULT_DISPUTED';out['limitations'].append('native_surrender_E_not_confirmed_false');return out
  out.update(terminalReason='NATIVE_TERMINAL',naturalWinner=candidates[0]);return out
 if any(r in ['LOCAL_NATIVE_VICTORY','LOCAL_NATIVE_DEFEAT']for r in results):out['terminalReason']='RESULT_DISPUTED';return out
 if reasons&{'SIMULATION_BUDGET_REACHED','TIME_LIMIT_REACHED'}:out['terminalReason']='TIME_LIMIT_REACHED';return out
 if reasons=={'OPERATOR_STOP'}:out['terminalReason']='RUNNER_INTERRUPTED';return out
 return out

def synchronize(attempt):
 states={};checks={};terminal={}
 for role in ['host','join']:
  p=attempt/'native'/role/'state-samples.jsonl';samples=list(rows(p));states[role]={x['witness']['frame']:x['witness']for x in samples};checks[role]={x['network']['checksumFrame']:x['network']['checksum']for x in samples if x['network']['checksumFrame']>0}
  terminal[role]=load(attempt/'native'/role/'internal.json').get('finalWitness')
  if terminal[role]:states[role][terminal[role]['frame']]=terminal[role]
 common=sorted(states['host'].keys()&states['join'].keys());gens=sorted(checks['host'].keys()&checks['join'].keys())
 return {'commonFrames':len(common),'witnessDifferences':[f for f in common if states['host'][f]!=states['join'][f]],'commonChecksumGenerations':len(gens),'checksumDifferences':[f for f in gens if checks['host'][f]!=checks['join'][f]],'terminalFrames':{r:t['frame']if t else None for r,t in terminal.items()},'terminalWitnessComparable':all(terminal.values())and terminal['host']['frame']==terminal['join']['frame'],'terminalWitnessEqual':all(terminal.values())and terminal['host']==terminal['join'],'scope':'sampled common native frames plus both final witnesses; unaligned terminal frames require review, not automatic scoring'}

def inspect_live(attempt):
 attempt=local(attempt);m=load(attempt/'manifest.json');errors=[];native={}
 for name,h in m['artifactsSHA256'].items():
  p=local(attempt/name);p.relative_to(attempt)
  if hashlib.sha256(logical(p)).hexdigest()!=h:errors.append('artifact_hash:'+name)
 for role in ['host','join']:
  p=attempt/'native'/role/'internal.json'
  if not p.exists():native[role]={};errors.append('missing_native_'+role);continue
  r=load(p);native[role]=r;expected=m['assignment'][role]['slot'];network=r.get('networkInitial',{})
  if not(network.get('bound')and network.get('localPlayer')==expected and network.get('host')==(role=='host')):errors.append('native_identity_'+role)
  if r.get('initialCredits')!=[4000,4000]or len(r.get('initial',{}).get('units',[]))!=4 or r.get('fixtures')or not r.get('fog',{}).get('enabled')or not r.get('fog',{}).get('lineOfSight'):errors.append('native_opening_'+role)
  if r.get('setup',{}).get('incomeMultiplier')!=1 or r.get('setup',{}).get('credits')!=4000:errors.append('native_config_'+role)
  if r.get('networkFinal',{}).get('desyncErrors',0)or r.get('networkFinal',{}).get('resyncCount',0):errors.append('native_sync_fault_'+role)
 if m['jarBefore']!=m['jarAfter']or m['jarAfter']!=JAR_SHA or m['mapSHA256']!=MAP_SHA or not m['sourceWindowStable']:errors.append('source_or_original_identity')
 if fingerprint(m['config'])!=m['configSHA256']:errors.append('config_fingerprint')
 hn=native['host'].get('networkInitial',{});jn=native['join'].get('networkInitial',{})
 if not hn.get('serverId')or hn.get('serverId')!=jn.get('serverId')or hn.get('seed')!=jn.get('seed'):errors.append('different_native_worlds')
 sync=synchronize(attempt)if all('final'in r for r in native.values())else None
 out=decide_live(native['host'],native['join'],m['assignment'],m['failure'],sync)
 if errors and out['terminalReason']=='NATIVE_TERMINAL':out['terminalReason']='RESULT_DISPUTED';out['naturalWinner']=None
 out.update(schema='b09-adjudication/1',matchId=m['matchId'],gameId=m['gameId'],attemptId=m['attemptId'],assignment=m['assignment'],manifestSHA256=sha(attempt/'manifest.json'),synchronization=sync,integrityErrors=errors,liveNativeEnd={role:{'frame':r.get('final',{}).get('frame'),'gameTimeMs':r.get('final',{}).get('gameTimeMs'),'wallNanos':r.get('runningWallNanos'),'nativeFlags':r.get('nativeFlags'),'endReason':r.get('endReason')}for role,r in native.items()},replayAcceptance=None,adjudicatedResult='PENDING_REPLAY_EVIDENCE'if out['naturalWinner']else'UNSCORED')
 return out

def validate_replay_output(folder,recording):
 r=load(folder/'internal.json');source=load(recording);target=source.get('finalWitness');observed={x['witness']['frame']:x['witness']for x in rows(folder/'internal.json.samples.jsonl')};observed[r['finalWitness']['frame']]=r['finalWitness']
 exact=observed.get(target['frame'])if target else None
 physical=exact is not None and all(v==exact.get(k)for k,v in target.items()if k!='eligibleLoss')
 comparison=load(folder/'witness-comparison.json');unexplained=[]
 references={x['witness']['frame']:x['witness']for x in rows(Path(recording).parent/source['sampleFile'])};references[target['frame']]=target
 for f in comparison['commonFrames']:
  if any(v!=observed[f].get(k)for k,v in references[f].items()if k!='eligibleLoss'):unexplained.append(f)
 ok=r.get('verdict')=='PASS'and r.get('normalNativeEndConfirmed')and r['final']['checksumMismatchCount']==0 and physical and not unexplained
 return {'accepted':ok,'nativePlayerVerdict':r.get('verdict'),'normalNativeEndConfirmed':r.get('normalNativeEndConfirmed'),'sameRecordedTerminalFrame':target['frame']if target else None,'terminalPhysicalEqual':physical,'commonFrames':len(comparison['commonFrames']),'unexplainedPhysicalDifferences':unexplained,'checksumMismatchCount':r['final']['checksumMismatchCount'],'oneXClip':r['realtimeClip'],'originalEligibleLossSuppressionAllowed':True,'resultScreenIgnoredForScoring':True,'internalSHA256':sha(folder/'internal.json')}

def finish(attempt):
 attempt=local(attempt)
 if(attempt/'archive-seal.json').exists():verify_seal(attempt/'archive-seal.json');return load(attempt/'adjudication.json')
 out=inspect_live(attempt);m=load(attempt/'manifest.json');replays={}
 for role in ['host','join']:
  rp=m['processes'].get(role,{}).get('replay');recording=attempt/'native'/role/'internal.json';rid=m['runId']+'-'+role
  if not rp or not Path(rp['path']).exists()or sha(rp['path'])!=rp['SHA256']or not rp['nativeClosed']:replays[role]={'accepted':False,'reason':'missing_unclosed_or_changed_replay'};continue
  if not load(recording).get('finalWitness'):replays[role]={'accepted':False,'reason':'live_world_unloaded_no_terminal_witness'};continue
  index=attempt/'replay-attempts.json';history=load(index)if index.exists()else{'schema':'b09-replay-attempts/1','entries':[]}
  candidates=[x for x in history['entries']if x['role']==role and(local(ROOT/x['output'])/'manifest.json').exists()]
  if candidates:output=local(ROOT/candidates[-1]['output'])
  else:
   unique=rid+'-'+uuid.uuid4().hex[:8];output=attempt/'replay-validation'/('B-08-replay-'+unique)
   entry={'role':role,'runId':unique,'output':str(output.relative_to(ROOT)).replace('\\','/'),'startedAt':now(),'inputSHA256':rp['SHA256']};history['entries'].append(entry);atomic(index,history)
   cmd=[sys.executable,str(ROOT/'scripts/b09_replay.py'),str(attempt/'replay-validation'),'--run-id',unique,'--replay',rp['path'],'--recording',str(recording),'--limit-frames',str(load(recording)['final']['frame']+200),'--wall-seconds','180','--realtime-seconds','3']
   with(attempt/(unique+'-replay-runner.log')).open('xb')as log:subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=230,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt'else 0)
   entry['returnedAt']=now();entry['manifestExists']=(output/'manifest.json').exists();atomic(index,history)
  try:
   replay_manifest=load(output/'manifest.json')
   if replay_manifest['input']['SHA256Before']!=rp['SHA256']or replay_manifest['inputSHA256After']!=rp['SHA256']:raise ValueError('replay_identity_changed')
   replays[role]=validate_replay_output(output,recording);replays[role].update(path=rp['path'],SHA256=rp['SHA256'],validationPath=str(output))
  except (OSError,KeyError,ValueError)as ex:replays[role]={'accepted':False,'reason':'playback_evidence_unavailable:'+type(ex).__name__}
 out['replayAcceptance']=replays;out['scoreEligible']=out['terminalReason']=='NATIVE_TERMINAL'and not out['integrityErrors']and all(r['accepted']for r in replays.values())
 out['adjudicatedResult']='NATURAL_WIN'if out['scoreEligible']else'PENDING_REPLAY_EVIDENCE'if out['naturalWinner']else'UNSCORED'
 atomic(attempt/'adjudication.json',out);return out

def seal(attempt):
 attempt=local(attempt);receipt=attempt/'archive-seal.json'
 if receipt.exists():verify_seal(receipt);return load(receipt)
 result=load(attempt/'adjudication.json');m=load(attempt/'manifest.json');files={str(p.relative_to(ROOT)).replace('\\','/'):sha(p)for p in attempt.rglob('*')if p.is_file()and p.name!='archive-seal.json'and not p.name.endswith('.pending')}
 for role in ['host','join']:
  rp=m['processes'].get(role,{}).get('replay')
  if rp:files[str(local(rp['path']).relative_to(ROOT)).replace('\\','/')]=sha(rp['path'])
 archive={'schema':'b09-archive-seal/1','matchId':m['matchId'],'gameId':m['gameId'],'attemptId':m['attemptId'],'sealedAt':now(),'filesSHA256':files,'adjudicationSHA256':sha(attempt/'adjudication.json'),'scoreEligible':result['scoreEligible'],'archiveAccepted':all(r['accepted']for r in result['replayAcceptance'].values()),'scope':'immutable evidence seal; archiveAccepted differs from natural win and scoreEligible'}
 atomic(receipt,archive);verify_seal(receipt);return archive

def verify_seal(receipt):
 a=load(receipt)
 for path,h in a['filesSHA256'].items():
  if hashlib.sha256(logical(local(ROOT/path))).hexdigest()!=h:raise ValueError('archive_integrity_failed:'+path)
 return a

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('attempt');p.add_argument('--live-only',action='store_true');a=p.parse_args();r=inspect_live(a.attempt)if a.live_only else finish(a.attempt);print(json.dumps(r,ensure_ascii=False))

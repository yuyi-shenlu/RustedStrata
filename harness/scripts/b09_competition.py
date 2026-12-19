"""Persistent BO6 orchestration with immutable per-attempt evidence and recomputed scores."""
import argparse,subprocess,sys
from b09_common import *
from b09_referee import finish,seal,verify_seal

def assignment(game):
 host=game['host'];join=game['slot1']if game['slot0']==host else game['slot0']
 return {'host':{'entrant':host,'slot':0 if game['slot0']==host else 1},'join':{'entrant':join,'slot':0 if game['slot0']==join else 1}}

def validate_config(c):
 if c['jarSHA256']!=JAR_SHA or c['mapSHA256']!=MAP_SHA:raise ValueError('original_identity_mismatch')
 if c['players']!=2 or c['startingCredits']!=4000 or c['fog']!='LOS'or c['incomeMultiplier']!=1 or c['nativeSpeedField']!=1:raise ValueError('unsupported_game_rule')
 names=[safe_name(e['id'])for e in c['entrants']]
 if len(set(names))!=2 or len(c['schedule'])!=6:raise ValueError('invalid_BO6')
 for e in c['entrants']:local(ROOT/e['script'])
 if len({g['gameId']for g in c['schedule']})!=6:raise ValueError('duplicate_game_id')
 for i,g in enumerate(c['schedule']):
  safe_name(g['gameId'])
  if {g['slot0'],g['slot1']}!=set(names)or g['host']not in names or g['pair']!=i//2+1:raise ValueError('invalid_assignment')
  if i%2 and(g['slot0']!=c['schedule'][i-1]['slot1']or g['slot1']!=c['schedule'][i-1]['slot0']):raise ValueError('pair_not_swapped')
 if c['automaticRetry']:raise ValueError('automatic_retry_requires_separate_policy')
 if not isinstance(c['safetyGameMs'],int)or c['safetyGameMs']<=0 or c['safetyWallSeconds']<=0 or c['outerRateMultiplier']<0:raise ValueError('invalid_budget')

def pins(c):
 paths=['scripts/'+n for n in JAVA]+['scripts/b09_common.py','scripts/b09_game.py','scripts/b09_referee.py','scripts/b09_competition.py','scripts/b09_replay.py','scripts/b08_replay_run.py','scripts/B07ReplayProbe.java']+[e['script']for e in c['entrants']]
 return {p:sha(ROOT/p)for p in dict.fromkeys(paths)}

def save(folder,state,event):
 state['revision']+=1;state['updatedAt']=now();state['lastEvent']=event
 checkpoint=folder/'checkpoints'/('%06d.json'%state['revision']);atomic(checkpoint,state);atomic(folder/'competition-state.json',state)

def verify_state(folder,state):
 validate_config(state['config'])
 if fingerprint(state['config'])!=state['configSHA256']:raise ValueError('state_config_changed')
 if [{k:v for k,v in g.items()if k!='attempts'}for g in state['games']]!=state['config']['schedule']:raise ValueError('persistent_schedule_changed')
 checkpoint=folder/'checkpoints'/('%06d.json'%state['revision'])
 if load(checkpoint)!=state:raise ValueError('state_checkpoint_mismatch')
 for path,h in state['sourceSHA256'].items():
  if sha(ROOT/path)!=h:raise ValueError('frozen_competition_source_changed:'+path)
 for game in state['games']:
  for attempt in game['attempts']:
   if attempt.get('seal'):
    p=local(ROOT/attempt['seal'])
    if sha(p)!=attempt['sealSHA256']:raise ValueError('seal_replaced')
    receipt=verify_seal(p)
    if (receipt['matchId'],receipt['gameId'],receipt['attemptId'])!=(state['matchId'],game['gameId'],attempt['attemptId']):raise ValueError('archive_identity_conflict')
    m=load(p.parent/'manifest.json')
    if m['assignment']!=assignment(game)or m['config']!=state['config']:raise ValueError('archive_assignment_or_config_conflict')

def scoreboard(folder,state):
 score={e['id']:0 for e in state['config']['entrants']};games=[]
 for game in state['games']:
  if not game['attempts']:continue
  chosen=game['attempts'][-1]
  if not chosen.get('seal'):continue
  result=load(ROOT/chosen['directory']/'adjudication.json')
  if result['scoreEligible']:score[result['naturalWinner']]+=1
  games.append({'gameId':game['gameId'],'attemptId':chosen['attemptId'],'assignment':assignment(game),'terminalReason':result['terminalReason'],'naturalWinner':result['naturalWinner'],'scoreEligible':result['scoreEligible'],'adjudicatedResult':result['adjudicatedResult'],'liveNativeEnd':result['liveNativeEnd'],'replays':result['replayAcceptance'],'synchronization':result['synchronization']})
 complete=len(games)==6;scored=sum(score.values())
 out={'schema':'b09-scoreboard/1','matchId':state['matchId'],'rulesVersion':state['config']['ruleVersion'],'naturalWins':score,'games':games,'scheduledGames':6,'sealedGames':len(games),'naturalTerminalGames':sum(g['terminalReason']=='NATIVE_TERMINAL'for g in games),'scoreEligibleGames':scored,'status':'BO6_COMPLETE'if complete and scored==6 else'SIX_ATTEMPTS_COMPLETE_UNSCORED'if complete else'IN_PROGRESS','champion':max(score,key=score.get)if scored==6 and len(set(score.values()))>1 else None,'E4':'E4_REQUIREMENTS_UNRESOLVED','scope':'live original results adjudicate; replay result screens never decide a winner; trusted local experiment, not legacy Relay certification'}
 atomic(folder/'scoreboard.json',out)
 lines=['# '+state['matchId'],'',out['status'],'','| Game | slot0 | slot1 | host | 原版状态 | 自然胜者 | 可计分 |','|---|---|---|---|---|---|---|']
 for g in games:
  seats={a['slot']:a['entrant']for a in g['assignment'].values()};lines.append('| '+ ' | '.join([g['gameId'],seats[0],seats[1],g['assignment']['host']['entrant'],g['terminalReason'],g['naturalWinner']or'UNSCORED',str(g['scoreEligible'])])+' |')
 lines+=['','自然胜场：'+json.dumps(score,ensure_ascii=False),'','各局时钟/墙钟、双端录像路径及SHA见scoreboard.json和独立adjudication；未完成不是平局或自然失败。']
 (folder/'match-report.md').write_text('\n'.join(lines)+'\n',encoding='utf8');return out

def resume(folder,max_games=None):
 folder=local(folder);state=load(folder/'competition-state.json');verify_state(folder,state);done=0
 for game in state['games']:
  if game['attempts']and game['attempts'][-1].get('seal'):continue
  if max_games is not None and done>=max_games:state['phase']='PAUSED_BETWEEN_GAMES';save(folder,state,'intentional_between_game_pause');break
  if game['attempts']:
   attempt=game['attempts'][-1];directory=ROOT/attempt['directory']
   if not(directory/'manifest.json').exists():
    state['phase']='INTERRUPTED_ATTEMPT_REQUIRES_REVIEW';save(folder,state,'no_automatic_mid_game_relaunch');raise RuntimeError('unfinished_attempt_preserved_explicit_new_attempt_required')
   save(folder,state,'recover_closed_native_attempt')
  else:
   aid='A01';rid=safe_name('b09-'+state['matchId']+'-'+game['gameId']+'-'+uuid.uuid4().hex[:8]);directory=folder/'games'/game['gameId']/aid
   attempt={'attemptId':aid,'directory':str(directory.relative_to(ROOT)).replace('\\','/'),'runId':rid,'phase':'CREATING'};game['attempts'].append(attempt);state['phase']='RUNNING_GAME';save(folder,state,'create_attempt_'+game['gameId'])
   spec={'matchId':state['matchId'],'gameId':game['gameId'],'attemptId':aid,'runId':rid,'assignment':assignment(game),'config':state['config'],'entrants':{e['id']:e for e in state['config']['entrants']}}
   specfile=folder/'games'/game['gameId']/(aid+'-spec.json');atomic(specfile,spec)
   with(folder/(game['gameId']+'-runner.log')).open('wb')as log:
    proc=subprocess.Popen([sys.executable,str(ROOT/'scripts/b09_game.py'),'--spec',str(specfile),'--attempt-dir',str(directory)],stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt'else 0)
    attempt['runnerPid']=str(proc.pid);save(folder,state,'runner_started_'+game['gameId']);attempt['runnerExit']=proc.wait()
  attempt['phase']='ADJUDICATING';save(folder,state,'native_closed_'+game['gameId'])
  finish(directory);seal(directory);receipt=directory/'archive-seal.json';attempt.update(phase='SEALED',seal=str(receipt.relative_to(ROOT)).replace('\\','/'),sealSHA256=sha(receipt));save(folder,state,'archive_verified_'+game['gameId']);out=scoreboard(folder,state);done+=1
  print(json.dumps({'gameId':game['gameId'],'sealed':True,'naturalWins':out['naturalWins'],'terminalReason':out['games'][-1]['terminalReason']}),flush=True)
 else:
  if state['phase']!='ALL_SIX_ATTEMPTS_SEALED':state['phase']='ALL_SIX_ATTEMPTS_SEALED';save(folder,state,'all_six_recorded')
 verify_state(folder,state);return scoreboard(folder,state)

def create(folder,match_id,config_path):
 folder=local(folder);folder.mkdir(parents=True,exist_ok=False);c=load(config_path);validate_config(c)
 if sha(GAME/'game-lib.jar')!=JAR_SHA or sha(GAME/MAP)!=MAP_SHA:raise ValueError('frozen_input_mismatch')
 for e in c['entrants']:e['SHA256']=sha(ROOT/e['script'])
 state={'schema':'b09-competition-state/1','matchId':safe_name(match_id),'createdAt':now(),'revision':0,'phase':'CREATED','config':c,'configSHA256':fingerprint(c),'sourceSHA256':pins(c),'games':[dict(g,attempts=[])for g in c['schedule']]}
 save(folder,state,'create_match');return state

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('command',choices=['create','run','verify','report']);p.add_argument('--match-dir',required=True);p.add_argument('--match-id');p.add_argument('--config',default=str(ROOT/'configs/b09-competition.json'));p.add_argument('--max-games',type=int);a=p.parse_args()
 folder=local(a.match_dir);name=a.match_id or folder.name
 with exclusive('competition-'+fingerprint(str(folder).casefold())[:32]):
  if a.command=='create':create(folder,name,a.config);print(json.dumps({'created':str(folder)}))
  elif a.command=='run':print(json.dumps(resume(folder,a.max_games),ensure_ascii=False))
  else:
   state=load(folder/'competition-state.json');verify_state(folder,state);print(json.dumps(scoreboard(folder,state),ensure_ascii=False))

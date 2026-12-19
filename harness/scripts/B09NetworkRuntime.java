import com.corrodinggames.rts.game.n;
import com.corrodinggames.rts.game.units.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.locks.LockSupport;

/** B08 original loop retained; the fourth internal player flag is native E (surrender). */
public final class B09NetworkRuntime {
 static Map<String,Object> map(Object...v){return NativeCommandChannel.map(v);}
 static NativeFullEngineSession session;static Path work,raw;static String role;static long began;
 static Map<String,Object> network(){var e=session.engine;return map("networked",e.bX.B,"host",e.bX.C,"started",e.bX.aW,"localPlayer",e.bs==null?null:e.bs.k,"bound",e.bs!=null&&e.bs==e.bX.z,"serverId",e.bX.ac(),"connections",e.bX.C(),"blockingFrame",e.bX.X,"desyncErrors",e.bX.ap,"resyncCount",e.bX.ar,"checksum",e.bX.am.a,"checksumFrame",e.bX.ah,"seed",e.bJ,"setupSeed",e.bX.ay.q);}
 static Map<String,Object> state(){var e=session.engine;return map("role",role,"pid",Long.toString(ProcessHandle.current().pid()),"frame",e.bx,"gameTimeMs",e.by,"outerCalls",session.outerCalls,"network",network(),"wallNanos",System.nanoTime()-began);}
 static Map<String,Object> witness(){var e=session.engine;List<Object> units=new ArrayList<>();List<am> sorted=new ArrayList<>();for(am u:am.bE.a())if(u!=null&&!u.ej)sorted.add(u);sorted.sort(Comparator.comparingLong(u->u.eh));for(am u:sorted){List<Object> queue=new ArrayList<>();if(u instanceof y)queue.addAll(NativeCommandLifecycleObserver.queue((y)u));units.add(map("id",Long.toString(u.eh),"type",u.r().i(),"player",u.bX.k,"x",u.eo,"y",u.ep,"hp",u.cu,"built",u.cm,"dead",u.bV,"tasks",queue));}return map("frame",e.bx,"by",e.by,"units",units,"credits",List.of(n.k(0).o,n.k(1).o),"eligibleLoss",List.of(n.k(0).F,n.k(1).F));}
 static void write(Path p,Object value)throws Exception {Files.writeString(p,A02ActionProbe.json(value)+"\n");}
 public static void main(String[]args){try{run(args);}catch(Throwable ex){ex.printStackTrace();try{write(raw,map("status","error","error",ex.toString(),"state",session==null?null:state()));}catch(Throwable ignored){}System.exit(1);}}
 static void run(String[]args)throws Exception {
  role=args[0];work=Paths.get(args[1]);raw=Paths.get(args[2]);Files.createDirectories(work);began=System.nanoTime();Thread.currentThread().setName("B09-engine-"+role);
  String originalMap="maps/skirmish/[p2]Small_Island (2p).tmx";session=new NativeFullEngineSession(originalMap,null,false);var e=session.engine;
  com.corrodinggames.librocket.scripts.ScriptEngine.createScriptEngine(null);
  e.bQ.networkPort=Integer.getInteger("b07.networkPort",5327);e.bQ.udpInMultiplayer=false;e.bQ.saveMultiplayerReplays=false;e.bX.y="B08-"+role;e.bX.q=false;e.bX.r=false;
  boolean _isRemoteJoin=System.getProperty("b07.remoteHost")!=null&&!System.getProperty("b07.remoteHost","").isEmpty();if(role.equals("host")&&!_isRemoteJoin){
   if(!e.bX.b(false))throw new IllegalStateException("native_listen_failed");
   e.bX.ay.a=e.bX.ay.a.values()[0];e.bX.ay.b=originalMap.substring("maps/skirmish/".length());e.bX.ay.d=2;
   int idx=-1;for(int k=0;k<9;k++)if(e.bX.e(k)==4000)idx=k;if(idx<0)throw new IllegalStateException("native_credit_selector_missing");
   e.bX.ay.c=idx;e.bX.ay.g=1;e.bX.ay.h=1;e.bX.ay.e=true;e.bX.az=originalMap;e.bX.a(e.bX.ay);
   write(work.resolve("listen.ready"),map("pid",Long.toString(ProcessHandle.current().pid()),"port",e.bQ.networkPort));
  }else {String _rh=System.getProperty("b07.remoteHost");if(_rh!=null&&!_rh.isEmpty()){if(!e.bX.a(e.bX.b(_rh,false)))throw new IllegalStateException("native_join_failed to "+_rh);}else{if(!e.bX.a(e.bX.b("127.0.0.1:"+e.bQ.networkPort,false)))throw new IllegalStateException("native_join_failed");}}
   boolean swapped=false;
   while(!e.bX.aW){e.bX.b(1f);e.bX.a(1f);if(role.equals("host")&&e.bX.C()>0&&Files.exists(work.resolve("start-lobby.signal"))){if(Boolean.getBoolean("b07.swap")&&!swapped){n host=e.bX.z;e.bX.a(host,1);host.r=1;n.k(0).r=0;e.bX.M();e.bX.P();swapped=true;}if(!e.bX.ae())throw new IllegalStateException("native_start_failed");}if(System.nanoTime()-began>Long.getLong("b08.lobbyWallSeconds",30)*1_000_000_000L)throw new IllegalStateException("native_lobby_timeout");Thread.sleep(2);}
  com.corrodinggames.rts.appFramework.n.r();
  if(!e.bG||e.bs==null||e.bs!=e.bX.z||!e.bX.B)throw new IllegalStateException("native_multiplayer_binding_failed");
  Map<String,Object> out=map("initial",session.state(),"networkInitial",network(),"initialCredits",List.of(n.k(0).o,n.k(1).o),"fixtures",false,"fog",map("enabled",e.bL.E,"lineOfSight",e.bL.F,"revealedMapSetup",e.bX.ay.e),"setup",map("credits",e.bX.e(e.bX.ay.c),"startingUnits",e.bX.ay.g,"incomeMultiplier",e.bX.ay.h));
  System.setProperty("b06.diskHistory","true");NativeAgentDispatcher d=new NativeAgentDispatcher(session,work.resolve("history"),128,new int[]{e.bs.k});
  NativeNetworkAttribution.attach(d.observer,raw.getParent().resolve("network-events.jsonl"));
  java.io.File replay=session.startRecording("B04-B07-"+raw.getParent().getFileName()+"-"+role+".replay");
  NativeAgentHttpService http=new NativeAgentHttpService(d,0,System.getenv("B05_TOKEN"),System.getenv("B05_TOKEN1"));
  write(work.resolve("ready.json"),map("url","http://127.0.0.1:"+http.port(),"worldEpoch",d.epoch,"playerId",e.bs.k,"serverPid",Long.toString(ProcessHandle.current().pid())));
  long admissionBegan=System.nanoTime();while(!Files.exists(work.resolve("start.signal"))){d.beforeFrame();if(System.nanoTime()-admissionBegan>50_000_000_000L)throw new IllegalStateException("test_admission_timeout");Thread.sleep(1);}
  List<Object> performance=new ArrayList<>();java.io.BufferedWriter samples=Files.newBufferedWriter(raw.getParent().resolve("state-samples.jsonl"),StandardOpenOption.CREATE_NEW);long sampleCount=0;int last=-1,max=am.bE.size();String reason="TIME_LIMIT_REACHED";int limit=Integer.getInteger("b07.gameMs",180000);long wall=Long.getLong("b07.wallSeconds",180)*1_000_000_000L;
  double target=Double.parseDouble(System.getProperty("b07.outerRateMultiplier","1"));long next=System.nanoTime(),running=next;long waits=0;boolean loadedAck=false;
  performance.add(map("state",state(),"metrics",B05AgentServer.counters()));
  try{
   while(System.nanoTime()-running<wall&&!Files.exists(work.resolve("stop.signal"))){
    if(Files.exists(work.resolve("disconnect.signal"))){out.put("beforeNativeDisconnect",session.state());out.put("beforeNativeDisconnectWitness",witness());e.bX.b("B08 native disconnect experiment");d.fail();reason="NATIVE_DISCONNECT_INJECTED";break;}
    if(e.bX.C()==0){d.fail();reason=role.equals("host")?"NATIVE_PEER_CONNECTION_LOST":"NATIVE_SERVER_CONNECTION_LOST";break;}
    if(!e.bX.B||e.bs!=e.bX.z||e.bs!=d.players.get(e.bs.k)||e.bX.ar>0){d.fail();reason="NETWORK_BINDING_OR_RESYNC_CHANGED";break;}
    NativeNetworkAttribution.drain();if(!Files.exists(work.resolve("hold-input.signal")))d.beforeFrame();int before=e.bx;session.step();if(role.equals("join")&&!loadedAck){e.bX.ad();loadedAck=true;out.put("loadedAck",map("afterFirstOriginalOuter",true,"nativeBq",e.bq,"frame",e.bx));}d.afterFrame();if(e.bx==before)waits++;max=Math.max(max,am.bE.size());
    if(e.bx!=last&&e.bx%300==0){last=e.bx;Map<String,Object> sample=state();sample.put("witness",witness());samples.write(A02ActionProbe.json(sample));samples.newLine();samples.flush();sampleCount++;write(work.resolve("progress.json"),state());if(e.bx%6000==0)performance.add(map("state",state(),"metrics",B05AgentServer.counters(),"dispatcher",d.stats()));}
    if(e.by>=limit){reason="SIMULATION_BUDGET_REACHED";break;}
    if(e.dq||e.dt){reason="NATIVE_TERMINAL";break;}
    if(!e.bX.B){reason="DISCONNECTED";break;}
    if(e.bX.bc){reason="NATIVE_START_FAILED";break;}
    if(target>0){next+=(long)(1e9/(60*target));long delay=next-System.nanoTime();if(delay>0)LockSupport.parkNanos(delay);else if(delay< -1_000_000_000L)next=System.nanoTime();}else if(session.outerCalls%60==0)Thread.sleep(1);
   }
   if(Files.exists(work.resolve("stop.signal")))reason="OPERATOR_STOP";out.put("status","recorded");
  }catch(Throwable ex){out.put("status","error");out.put("error",ex.toString());reason="ERROR";}
  out.put("endReason",reason);out.put("final",e.bL==null?state():session.state());out.put("finalSnapshotUnavailable",e.bL==null);out.put("networkFinal",network());out.put("naturalResult",e.dq?"LOCAL_NATIVE_VICTORY":e.dt?"LOCAL_NATIVE_DEFEAT":"ONGOING");out.put("nativeFlags",map("dq",e.dq,"dt",e.dt,"p0",List.of(n.k(0).F,n.k(0).G,n.k(0).H,n.k(0).E),"p1",List.of(n.k(1).F,n.k(1).G,n.k(1).H,n.k(1).E)));out.put("finalWitness",e.bL==null?null:witness());
  samples.close();out.put("sampleFile","state-samples.jsonl");out.put("sampleCount",sampleCount);out.put("maxUnits",max);out.put("noCoreOuterCalls",waits);out.put("runningWallNanos",System.nanoTime()-running);out.put("requestedOuterRateMultiplier",target);out.put("nativeSpeed",map("bt",e.bt,"H",e.H));
  d.close();NativeNetworkAttribution.finish();out.put("networkAttribution",NativeNetworkAttribution.stats());e.cb.e();out.put("dispatcher",d.stats());out.put("http",http.stats());out.put("trace",NativeEngineTrace.state());out.put("observerFault",d.observer.fault);out.put("hookFailures",NativeCommandLifecycleHooks.failures);out.put("replay",map("path",replay.getAbsolutePath(),"bytes",replay.length(),"closed",!e.cb.i()));performance.add(map("state",state(),"metrics",B05AgentServer.counters()));out.put("performance",performance);write(raw,out);write(work.resolve("closed.signal"),map("reason",reason));Thread.sleep(Long.getLong("b08.closeGraceMs",1500));http.close();e.bX.b("B07 isolated experiment complete");System.exit(reason.equals("ERROR")?1:0);
 }
}

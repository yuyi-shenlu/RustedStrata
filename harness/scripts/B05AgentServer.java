import com.corrodinggames.rts.game.units.*;
import com.corrodinggames.rts.game.n;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.lang.management.*;
import java.util.*;

/** Isolated native host. HTTP and the independent client never run the original loop. */
public final class B05AgentServer extends A03NativeProbe {
    static Map<String,Object> counters(){long gc=0,gct=0;for(GarbageCollectorMXBean b:ManagementFactory.getGarbageCollectorMXBeans()){gc+=Math.max(0,b.getCollectionCount());gct+=Math.max(0,b.getCollectionTime());}
        return map("wallNanos",Long.toString(System.nanoTime()),"processCpuNanos",Long.toString(((com.sun.management.OperatingSystemMXBean)ManagementFactory.getOperatingSystemMXBean()).getProcessCpuTime()),
            "heapUsed",ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getUsed(),"gcCollections",gc,"gcTimeMs",gct);}
    static boolean place(as type,float x,float yy,n player)throws Exception {am t=am.a(type);return(Boolean)Class.forName("com.corrodinggames.rts.game.units.d.d").getMethod("a",as.class,float.class,float.class,n.class).invoke(null,type,x-t.cZ()+1,yy-t.da()+1,player);}
    static am initial(String type,n player,float x,float yy){team=player;am u=fixture(ar.a(type),null);u.eo=x;u.ep=yy;return u;}
    static Object fog(am u,n p){engine.bL.a(u.eo,u.ep);return p.N==null?null:p.N[engine.bL.T][engine.bL.U];}
    static List<Object> visibility(NativeAgentDispatcher dispatcher){List<Object> rows=new ArrayList<>();for(am u:am.bE.a())if(u!=null&&!u.ej)for(n player:dispatcher.players.values())
        rows.add(map("viewer",Integer.toString(player.k),"id",Long.toString(u.eh),"owner",Integer.toString(u.bX.k),"type",u.r().i(),"x",u.eo,"y",u.ep,"nativeVisible",u.d(player),"publicVisible",dispatcher.projection.visible(u,player),"fog",fog(u,player),"dead",u.bV));return rows;}
    public static void main(String[] args){Thread.currentThread().setName("B05-engine");Map<String,Object> out=new LinkedHashMap<>();NativeAgentHttpService http=null;NativeAgentDispatcher dispatcher=null;java.io.File replay=null;NativeFullEngineSession session=null;
        Path output=Paths.get(args[0]),ready=Paths.get(args[1]),work=Paths.get(args[2]);List<Object> perf=new ArrayList<>();String error=null;
        try{
            Files.createDirectories(work);S=Class.forName("com.corrodinggames.rts.game.units.a.s");session=new NativeFullEngineSession("maps/skirmish/[p2]Small_Island (2p).tmx");engine=session.engine;
            n p0=engine.bs,p1=n.k(1);p0.o=100000;p1.o=100000;
            List<Object> fixtures=new ArrayList<>();for(float[] point:new float[][]{{850,1770},{890,1770}}){am u=initial("c_tank",p0,point[0],point[1]);fixtures.add(map("id",Long.toString(u.eh),"type",u.r().i(),"player",0,"point",Arrays.asList(point[0],point[1])));}
            for(Object[] row:new Object[][]{{p0,1400f,1660f},{p1,1320f,1500f}}){n p=(n)row[0];float x=(Float)row[1],yy=(Float)row[2];
                if(!place(ar.a("mechFactory"),x,yy,p))throw new IllegalStateException("invalid initial native factory footprint");am u=initial("mechFactory",p,x,yy);fixtures.add(map("id",Long.toString(u.eh),"type",u.r().i(),"player",p.k,"point",Arrays.asList(x,yy),"nativePlacementChecked",true));}
            // 初始姿态也走原生包。
            com.corrodinggames.rts.gameFramework.e stance=engine.cf.b(p0);stance.p=p0;for(am u:am.bE.a())if(u!=null&&u.bX==p0&&u.r().i().equals("c_tank"))stance.a((y)u);
            Class<?> posture=Class.forName("com.corrodinggames.rts.game.units.a");stance.getClass().getMethod("a",posture).invoke(stance,Enum.valueOf((Class)posture,"holdFire"));
            dispatcher=new NativeAgentDispatcher(session,work.resolve("history"),Integer.getInteger("b05.queueCapacity",128));dispatcher.observer.beginCase("external_agent_full_engine");
            replay=session.startRecording("B04-"+output.getFileName().toString().replace(".json","")+".replay");
            out.put("initial",session.state());out.put("fixtures",fixtures);out.put("fixturePolicy","initial units/credits/seed only; stance via original native packet; no fog assignment or running relocation");out.put("initialVisibility",visibility(dispatcher));
            http=new NativeAgentHttpService(dispatcher,0,System.getenv("B05_TOKEN"),System.getenv("B05_TOKEN1"));
            Files.writeString(ready,NativeAgentJson.stringify(map("url","http://127.0.0.1:"+http.port(),"serverPid",Long.toString(ProcessHandle.current().pid()),"worldEpoch",dispatcher.epoch))+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
            long max=Long.getLong("b05.maxOuterCalls",120000L),deadline=System.nanoTime()+TimeUnitSeconds(120);perf.add(map("frame",engine.bx,"label","ready","metrics",counters()));
            while(session.outerCalls<max&&System.nanoTime()<deadline&&!Files.exists(work.resolve("stop.signal"))){
                if(Files.exists(work.resolve("hold-input.signal"))){Files.writeString(work.resolve("hold-ack"),Integer.toString(engine.bx),StandardCharsets.UTF_8);java.util.concurrent.locks.LockSupport.parkNanos(1_000_000);continue;}
                dispatcher.beforeFrame();session.step();dispatcher.afterFrame();if(session.outerCalls%1000==0)perf.add(map("frame",engine.bx,"metrics",counters(),"queue",dispatcher.queue.size(),"jobs",dispatcher.processed,"eventCount",dispatcher.observer.sequence));
            }
            out.put("endReason",Files.exists(work.resolve("stop.signal"))?"trusted_stop_signal":session.outerCalls>=max?"outer_call_limit":"wall_deadline");
            dispatcher.close();engine.cb.e();out.put("nativeReplay",map("path",replay.getAbsolutePath(),"bytes",replay.length(),"closed",!engine.cb.i()));
            out.put("final",session.state());out.put("finalVisibility",visibility(dispatcher));out.put("dispatcher",dispatcher.stats());out.put("httpAtClose",http.stats());out.put("trace",NativeEngineTrace.state());out.put("observerFault",dispatcher.observer.fault);out.put("hookFailures",NativeCommandLifecycleHooks.failures);
            List<Object> receipts=new ArrayList<>();for(NativeAgentDispatcher.Entry e:dispatcher.entries.values())receipts.add(map("player",e.player,"externalId",e.externalId,"internalId",e.internalId,"engineSubmitted",e.engineSubmitted,"publicJson",e.safeJson.get()));out.put("requests",receipts);
            List<Object> archives=new ArrayList<>();try(var files=Files.list(dispatcher.history.directory)){for(Path p:(Iterable<Path>)files.sorted()::iterator)if(!p.equals(dispatcher.history.eventsPath))archives.add(map("file",p.getFileName().toString(),"content",Files.readString(p,StandardCharsets.UTF_8)));}out.put("historyArchive",archives);
            out.put("dispatchLatencies",dispatcher.monitor.latencies);perf.add(map("frame",engine.bx,"label","closed","metrics",counters()));
            Files.copy(dispatcher.history.eventsPath,Paths.get(output.toString().replace(".json",".events.jsonl")));Files.copy(work.resolve("engine-jobs.jsonl"),Paths.get(output.toString().replace(".json",".engine-jobs.jsonl")));
            Files.writeString(work.resolve("closed.ready"),dispatcher.epoch,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
            // 关闭状态只保留安全缓存查询。
            java.util.concurrent.locks.LockSupport.parkNanos(3_000_000_000L);
            out.put("http",http.stats());out.put("status","recorded");
        }catch(Throwable ex){error=ex.toString();out.put("status","error");out.put("error",error);if(dispatcher!=null)try{dispatcher.fail();out.put("worldAfterError",dispatcher.worlds.get(0));}catch(Throwable ignored){}ex.printStackTrace();}
        finally{if(http!=null)http.close();}
        out.put("performance",perf);out.put("scope","original full engine; independent loopback HTTP; offline native recording; explicit initial fixture; no network matches or E4");
        try{Files.writeString(output,A02ActionProbe.json(out)+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);}catch(Exception e){e.printStackTrace();System.exit(2);}System.exit(error==null?0:1);
    }
    static long TimeUnitSeconds(int seconds){return seconds*1_000_000_000L;}
}

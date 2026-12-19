import com.corrodinggames.rts.game.units.*;
import com.corrodinggames.rts.game.n;
import android.graphics.PointF;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.lang.management.*;
import java.util.*;

/** All scenario progress comes from the original outer frame entry. */
public final class B04IntegrationProbe extends A03NativeProbe {
    static NativeFullEngineSession session;static NativeCommandLifecycleObserver observer;static NativeActionChannel actions;static NativeCommandChannel commands;
    static List<Object> cases=new ArrayList<>(),physical=new ArrayList<>(),metrics=new ArrayList<>();static int serial;
    static NativeObserverHistory history;static String blinkRequest,productionRequest;static NativeFullEngineObservation monitoring;
    static y tankA,tankB,builder;static am factory,gunship,submarine;
    static List<Object> fixtures=new ArrayList<>();
    static final com.sun.management.OperatingSystemMXBean os=(com.sun.management.OperatingSystemMXBean)ManagementFactory.getOperatingSystemMXBean();
    static long started=System.nanoTime();
    static Map<String,Object> perf(String label){long gc=0,gct=0;for(GarbageCollectorMXBean b:ManagementFactory.getGarbageCollectorMXBeans()){gc+=Math.max(0,b.getCollectionCount());gct+=Math.max(0,b.getCollectionTime());}
        return map("label",label,"frame",engine.bx,"gameTimeMs",engine.by,"wallNanos",System.nanoTime()-started,"processCpuNanos",os.getProcessCpuTime(),"heapUsed",ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getUsed(),
            "heapCommitted",ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getCommitted(),"gcCollections",gc,"gcTimeMs",gct,"availableProcessors",os.getAvailableProcessors(),
            "eventsRetained",observer==null?0:observer.events.size(),"eventsEmitted",observer==null?0:observer.sequence,"requestsRetained",observer==null?0:observer.requests.size(),
            "lineageActors",observer==null?0:observer.lineage.size(),"packetReferences",observer==null?0:observer.packetRequests.size(),"itemReferences",actions==null?0:actions.itemTokens.size());}
    static void advance(int calls){for(int k=0;k<calls;k++){
        session.step();if(!observer.frames.isEmpty()||observer.extensions.stream().anyMatch(x->!x.balanced()))observer.coverageFault("unbalanced full native frame boundary");
    }}
    static NativeCommandChannel.Ticket command(NativeCommandChannel.Kind kind,boolean append,float x,float y,String type,y... actors)throws Exception {
        List<Long> ids=new ArrayList<>();for(y actor:actors)ids.add(actor.eh);
        long began=System.nanoTime();NativeCommandChannel.Ticket ticket=observer.submit(commands,new NativeCommandChannel.Request("B04-"+(++serial),ids,kind,append?NativeCommandChannel.QueuePolicy.APPEND:NativeCommandChannel.QueuePolicy.REPLACE,x,y,null,type,1));
        monitoring.submitted(ticket.request.requestId,began,session.outerCalls);return ticket;
    }
    static String action(am actor,String id,PointF point,boolean cancel)throws Exception {
        String rid="B04-"+(++serial);long began=System.nanoTime();actions.submit(new NativeActionChannel.Request(rid,observer.worldEpoch,actor.eh,id,point,null,cancel));monitoring.submitted(rid,began,session.outerCalls);return rid;
    }
    static Map<String,Object> snap(am actor)throws Exception {Map<String,Object> row=actions.snapshot(actor);for(Object q:(List<?>)row.get("queue"))((Map<?,?>)q).remove("diagnosticItemToken");row.put("waypoint",actor instanceof y?NativeCommandLifecycleObserver.queue((y)actor):null);return row;}
    static Object query(String id){return observer.queryInternal(id);}
    static void finish(String name,am... actors)throws Exception {List<Object> rows=new ArrayList<>();for(am u:actors)rows.add(snap(u));physical.add(map("caseId",name,"frame",engine.bx,"by",engine.by,"credits",team.o,"units",rows));}
    static y initial(String type,float x,float yy){y actor=(y)fixture(ar.a(type),null);actor.eo=x;actor.ep=yy;return actor;}
    static void setup()throws Exception {
        S=Class.forName("com.corrodinggames.rts.game.units.a.s");session=new NativeFullEngineSession("maps/skirmish/[p2]Small_Island (2p).tmx");engine=session.engine;team=engine.bs;
        for(am u:am.bE.a())if(u!=null&&u.bX==team&&u.r().i().equals("builder"))builder=(y)u;
        if(builder==null)throw new IllegalStateException("map did not create local builder");
        team.o=100000;tankA=initial("c_tank",850,1770);tankB=initial("c_tank",890,1770);
        as factoryType=ar.a("mechFactory");float[] factoryPoint=null;
        for(float[] p:new float[][]{{1100,1980},{1400,1660},{1460,1560},{800,1980}})if(place(factoryType,p[0],p[1])&&place(factoryType,p[0]-20,p[1]-20)&&place(factoryType,p[0]+20,p[1]+20)){factoryPoint=p;break;}
        if(factoryPoint==null)throw new IllegalStateException("no native-valid initial factory footprint");
        factory=initial("mechFactory",factoryPoint[0],factoryPoint[1]);gunship=initial("experimentalGunship",1200,1600);
        submarine=initial("attackSubmarine",100,100);if(!submarine.cJ())throw new IllegalStateException("submarine fixture must be over native water");
        observer=new NativeCommandLifecycleObserver(engine,"B04-full-world-1",!Boolean.getBoolean("b02.control"));actions=new NativeActionChannel(engine,team,observer);commands=new NativeCommandChannel(engine,team);
        monitoring=new NativeFullEngineObservation(observer);
        for(am u:List.of(tankA,tankB,factory,gunship,submarine))fixtures.add(map("id",Long.toString(u.eh),"type",u.r().i(),"point",Arrays.asList(u.eo,u.ep),"origin","initial_fixture_not_native_acquisition"));
        fixtures.add(map("initialCredits",100000,"initialSeed",20261021,"factoryPlacementPredicateBeforeCreation",true,"source","native d.d.a(type,point,team) plus neighboring footprint checks"));
    }
    static void batchAndAppend()throws Exception {
        String name="batch_append_native_path";observer.beginCase(name);Object before=List.of(snap(tankA),snap(tankB));
        NativeCommandChannel.Ticket first=command(NativeCommandChannel.Kind.MOVE,false,1350,1550,null,tankA,tankB);
        NativeCommandChannel.Ticket second=command(NativeCommandChannel.Kind.MOVE,true,1500,1850,null,tankA,tankB);
        Object held=List.of(query(first.request.requestId),query(second.request.requestId));List<Object> samples=new ArrayList<>();
        for(int f=0;f<1800;f++){advance(1);if(f%60==0)samples.add(map("frame",engine.bx,"a",snap(tankA),"b",snap(tankB)));}
        List<Object> terrain=new ArrayList<>();for(float[] point:new float[][]{{850,1770},{1350,1550},{1500,1850}}){int tx=(int)(point[0]/engine.bL.n),ty=(int)(point[1]/engine.bL.o);terrain.add(map("point",Arrays.asList(point[0],point[1]),"tile",Arrays.asList(tx,ty),"blocked",engine.bU.a(tankA.h(),tx,ty),"source","native PathEngine.a(movement,tileX,tileY)"));}
        cases.add(map("caseId",name,"before",before,"held",held,"samples",samples,"terrain",terrain,"first",query(first.request.requestId),"second",query(second.request.requestId)));
        finish(name,tankA,tankB);
    }
    static void interrupt()throws Exception {
        String name="replace_stop_external_source";observer.beginCase(name);
        NativeCommandChannel.Ticket old=command(NativeCommandChannel.Kind.MOVE,false,850,1550,null,tankA);advance(40);Object progress=snap(tankA);
        NativeCommandChannel.Ticket replace=command(NativeCommandChannel.Kind.MOVE,false,1500,1900,null,tankA);advance(30);Object running=snap(tankA);
        NativeCommandChannel.Ticket stop=command(NativeCommandChannel.Kind.STOP,false,0,0,null,tankA);advance(1);Object stopped=snap(tankA);advance(120);
        NativeCommandChannel.Ticket externalOld=command(NativeCommandChannel.Kind.MOVE,false,950,1750,null,tankB);advance(10);
        com.corrodinggames.rts.gameFramework.e external=engine.cf.b(team);external.p=team;external.a(tankB);external.a(1500,1700);advance(300);
        cases.add(map("caseId",name,"progress",progress,"running",running,"stopped",stopped,"after",snap(tankA),"old",query(old.request.requestId),"replace",query(replace.request.requestId),"stop",query(stop.request.requestId),"externalOld",query(externalOld.request.requestId)));
        finish(name,tankA,tankB);
    }
    static void production()throws Exception {
        String name="dynamic_production_full_loop";observer.beginCase(name);Object menu=actions.discover(factory.eh);Set<am> before=live();double credits=team.o;
        String id=action(factory,"u_mechArtillery",null,false);productionRequest=id;Object held=query(id);advance(1);Object enqueued=snap(factory);advance(120);Object progress=snap(factory);
        int steps=121;while(queued(factory)>0&&steps<4000){advance(1);steps++;}List<Object> created=new ArrayList<>();for(am u:live())if(!before.contains(u)&&!u.ej)created.add(snap(u));actions.sample(id,"after_full_loop_production");
        cases.add(map("caseId",name,"menu",menu,"requestId",id,"creditsBefore",credits,"held",held,"enqueued",enqueued,"progress",progress,"steps",steps,"created",created,"query",query(id)));
        finish(name,factory);
    }
    static boolean place(as type,float x,float yy)throws Exception {am template=am.a(type);return (Boolean)Class.forName("com.corrodinggames.rts.game.units.d.d").getMethod("a",as.class,float.class,float.class,n.class).invoke(null,type,x-template.cZ()+1,yy-template.da()+1,team);}
    static void construction()throws Exception {
        String name="map_builder_path_blueprint_completion";observer.beginCase(name);as type=ar.a("landFactory");float[] chosen=null;
        for(int x=700;x<=1600&&chosen==null;x+=20)for(int yy=1440;yy<=1980&&chosen==null;yy+=20){double d=Math.hypot(builder.eo-x,builder.ep-yy);if(d>=420&&d<=650&&place(type,x,yy))chosen=new float[]{x,yy};}
        if(chosen==null)throw new IllegalStateException("no valid far construction point");
        Object initial=snap(builder);Set<am> before=live();double credits=team.o;NativeCommandChannel.Ticket ticket=command(NativeCommandChannel.Kind.BUILD,false,chosen[0],chosen[1],"landFactory",builder);
        List<Object> samples=new ArrayList<>();am blueprint=null;Object first=null;int firstFrame=-1,steps=0;float maxProgress=0;
        while(steps<12000){advance(1);steps++;
            if(blueprint==null)for(am u:live())if(!before.contains(u)&&u.r()==type&&!u.bV){blueprint=u;first=snap(u);firstFrame=engine.bx;}
            if(steps%120==0)samples.add(map("frame",engine.bx,"builder",snap(builder),"blueprint",blueprint==null?null:snap(blueprint),"credits",team.o));
            if(blueprint!=null){maxProgress=Math.max(maxProgress,blueprint.cm);if(blueprint.cm>=1||blueprint.bV)break;}
        }
        Map<?,?> start=(Map<?,?>)initial;
        cases.add(map("caseId",name,"initialBuilder",initial,"builderWasMapCreated",true,"requestedPoint",Arrays.asList(chosen[0],chosen[1]),"placementPredicate",true,"initialDistance",Math.hypot(((Number)start.get("x")).floatValue()-chosen[0],((Number)start.get("y")).floatValue()-chosen[1]),
            "creditsBefore",credits,"creditsAfter",team.o,"steps",steps,"firstBlueprintFrame",firstFrame,"firstBlueprint",first,"samples",samples,"builderAfter",snap(builder),"after",blueprint==null?null:snap(blueprint),"maxProgress",maxProgress,"query",query(ticket.request.requestId)));
        if(blueprint!=null)finish(name,builder,blueprint);else finish(name,builder);
    }
    static void modesAndBlink()throws Exception {
        String name="mode_blink_original_global_updates";observer.beginCase(name);
        String surface=action(submarine,"151",null,false);advance(300);Object up=snap(submarine);String dive=action(submarine,"152",null,false);advance(1);Object immediate=snap(submarine);advance(300);Object down=snap(submarine);
        String unlock=action(gunship,"_19",null,false);advance(1);int unlockSteps=1;while(queued(gunship)>0&&unlockSteps<4000){advance(1);unlockSteps++;}
        String blink=action(gunship,"_20",new PointF(1450,1750),false);blinkRequest=blink;Object before=snap(gunship);advance(1);Object enqueued=snap(gunship);List<Object> samples=new ArrayList<>();
        for(int j=0;j<180;j++){advance(1);if(j<85||j%20==0)samples.add(map("frame",engine.bx,"state",snap(gunship)));}actions.sample(blink,"after_global_projectile_updates");
        cases.add(map("caseId",name,"surface",query(surface),"up",up,"dive",query(dive),"immediate",immediate,"down",down,"unlock",query(unlock),"unlockSteps",unlockSteps,
            "blink",query(blink),"before",before,"enqueued",enqueued,"samples",samples,"after",snap(gunship)));
        finish(name,submarine,gunship);
    }
    static void steady()throws Exception {
        String name="continuous_performance";observer.beginCase(name);Map<String,Object> before=perf("steady_begin");List<Object> checkpoints=new ArrayList<>();
        int frames=Integer.getInteger("b04.frames",12000);
        for(int k=0;k<frames;k++){
            if(k%600==0)command(NativeCommandChannel.Kind.MOVE,false,k%1200==0?850:1500,1800,null,tankA,tankB);
            if(k%600==300)command(NativeCommandChannel.Kind.STOP,false,0,0,null,tankA,tankB);
            advance(1);if(history!=null&&(k+1)%600==0)history.checkpoint(1000);
            if((k+1)%1000==0){Map<String,Object> m=perf("steady_"+(k+1));if(history!=null)m.put("history",history.stats());metrics.add(m);checkpoints.add(map("frame",engine.bx,"a",snap(tankA),"b",snap(tankB),"credits",team.o));}
        }
        Map<String,Object> after=perf("steady_end");cases.add(map("caseId",name,"before",before,"after",after,"checkpoints",checkpoints,"frameInputs",frames));finish(name,tankA,tankB);
    }
    static void retention()throws Exception {
        observer.beginCase("safe_history_retention");if(history==null){cases.add(map("caseId","safe_history_retention","disabled",true));return;}
        NativeCommandChannel.Ticket held=command(NativeCommandChannel.Kind.MOVE,false,1300,1700,null,tankA);String id=held.request.requestId;
        Object heldBefore=query(id);Object heldCheckpoint=history.checkpoint(1000);Object heldAfter=query(id);advance(20);
        command(NativeCommandChannel.Kind.STOP,false,0,0,null,tankA);advance(1);Object retired=history.checkpoint(1000);
        String duplicate=null;try{observer.submit(commands,held.request);}catch(Exception ex){duplicate=ex.getMessage();}
        cases.add(map("caseId","safe_history_retention","heldBefore",heldBefore,"heldCheckpoint",heldCheckpoint,"heldAfter",heldAfter,"afterTerminal",retired,
            "heldQueryJson",history.queryJson(id),"heldEvidenceLines",history.evidenceJsonFor(id),"productionQueryJson",history.queryJson(productionRequest),"blinkQueryJson",history.queryJson(blinkRequest),"duplicate",duplicate));
        finish("safe_history_retention",tankA);
    }
    interface Case {void run()throws Exception;}
    static void run(String name,Case experiment){try{experiment.run();}catch(Throwable ex){ex.printStackTrace();cases.add(map("caseId",name,"error",ex.toString()));}}
    public static void main(String[] args){Map<String,Object> out=new LinkedHashMap<>();try{
        setup();java.io.File replay=null;if(!Boolean.getBoolean("b04.noReplay"))replay=session.startRecording("B04-"+Paths.get(args[0]).getFileName().toString().replace(".json","")+".replay");
        if(!Boolean.getBoolean("b04.noHistory"))history=new NativeObserverHistory(observer,args.length>2?Paths.get(args[2]):Paths.get(args[0]+".history"));out.put("initial",session.state());out.put("fixtures",fixtures);metrics.add(perf("initialized"));
        run("batch",B04IntegrationProbe::batchAndAppend);run("interrupt",B04IntegrationProbe::interrupt);run("production",B04IntegrationProbe::production);run("construction",B04IntegrationProbe::construction);run("effects",B04IntegrationProbe::modesAndBlink);run("retention",B04IntegrationProbe::retention);run("steady",B04IntegrationProbe::steady);
        metrics.add(perf("final"));out.putAll(map("status","recorded","cases",cases,"physicalResults",physical,"final",session.state(),"trace",NativeEngineTrace.state(),"performance",metrics,
            "observerFault",observer.fault,"hookFailures",NativeCommandLifecycleHooks.failures,"eventCount",observer.sequence,"residentEvents",observer.events.size(),"registeredRequests",observer.requests.size(),"instrumented",observer.instrumented,"dispatchLatencies",monitoring.latencies,"unobservedDispatchTimingCount",monitoring.pendingLatency.size()));
        if(history!=null){out.put("history",history.checkpoint(1000));history.close();Files.copy(history.eventsPath,Paths.get(args[1]));
            List<Object> archive=new ArrayList<>();try(java.util.stream.Stream<Path> files=Files.list(history.directory)){for(Path p:(Iterable<Path>)files.sorted()::iterator)if(!p.equals(history.eventsPath))archive.add(map("file",p.getFileName().toString(),"content",Files.readString(p,StandardCharsets.UTF_8)));}
            Files.writeString(Paths.get(args[0].replace(".json",".history.json")),json(map("worldEpoch",observer.worldEpoch,"files",archive))+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
        }else observer.writeEvents(Paths.get(args[1]));
        if(replay!=null){engine.cb.e();out.put("nativeReplay",map("path",replay.getAbsolutePath(),"bytes",replay.length(),"closed",!engine.cb.i()));}
    }catch(Throwable ex){out.put("status","error");out.put("error",ex.toString());java.io.StringWriter log=new java.io.StringWriter();ex.printStackTrace(new java.io.PrintWriter(log));out.put("stack",log.toString());ex.printStackTrace();}
    try{Files.writeString(Paths.get(args[0]),json(out)+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);}catch(Exception ex){ex.printStackTrace();}System.exit(0);}
}

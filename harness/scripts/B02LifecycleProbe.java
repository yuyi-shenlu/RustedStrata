import android.content.ServerContext;
import com.corrodinggames.rts.game.units.*;
import com.corrodinggames.rts.gameFramework.e;
import com.corrodinggames.rts.gameFramework.l;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Native experiments use original controller/updates; initial actor placement and HP are fixtures. */
public final class B02LifecycleProbe extends B01NativeCommandProbe {
    static NativeCommandLifecycleObserver observer;
    static int b02Serial;
    static List<Object> cases=new ArrayList<>(),physical=new ArrayList<>();
    static NativeCommandChannel.Request req(NativeCommandChannel.Kind kind,boolean append,float x,float yy,Long target,String type,am... actors) {
        return new NativeCommandChannel.Request("B02-"+(++b02Serial),ids(actors),kind,
            append?NativeCommandChannel.QueuePolicy.APPEND:NativeCommandChannel.QueuePolicy.REPLACE,x,yy,target,type,1);
    }
    static NativeCommandChannel.Ticket send(NativeCommandChannel.Request r,boolean drain) throws Exception {
        NativeCommandChannel.Ticket ticket=observer.submit(channel,r);if(drain)observer.drain();return ticket;
    }
    static NativeCommandChannel.Ticket m(boolean append,float x,float yy,am... actors) throws Exception {
        return send(req(NativeCommandChannel.Kind.MOVE,append,x,yy,null,null,actors),true);
    }
    static NativeCommandChannel.Ticket repair(y actor,am target) throws Exception {
        return send(req(NativeCommandChannel.Kind.REPAIR,false,0,0,target.eh,null,actor),true);
    }
    static Object q(NativeCommandChannel.Ticket t){return observer.queryInternal(t.request.requestId);}
    static void step(int count,y... actors){for(int i=0;i<count;i++)for(y actor:actors)observer.update(actor,1f);}
    static void externalMove(boolean append,float x,float yy,y... actors) {
        e command=engine.cf.b(team);command.p=team;command.a(new ArrayList<y>(Arrays.asList(actors)));command.e=append;command.a(x,yy);
    }
    static Object states(am... actors){List<Object> list=new ArrayList<>();for(am actor:actors)list.add(NativeCommandChannel.state(actor.eh));return list;}
    static void finish(String name,am... actors){physical.add(map("caseId",name,"states",states(actors)));for(am actor:actors)actor.ci();}
    static void held() throws Exception {
        String name="held_submission_then_native_move";observer.beginCase(name);
        y a=actor("c_interceptor",600,600),b=actor("c_interceptor",640,600);
        NativeCommandChannel.Ticket ticket=send(req(NativeCommandChannel.Kind.MOVE,false,1000,600,null,null,a,b),false);
        Object held=q(ticket);Object heldPhysical=states(a,b);observer.drain();Object admitted=q(ticket);step(500,a,b);
        cases.add(map("caseId",name,"held",held,"heldPhysical",heldPhysical,"admitted",admitted,"end",q(ticket)));finish(name,a,b);
    }
    static void capacity() throws Exception {
        String name="partial_batch_capacity";observer.beginCase(name);
        y a=actor("c_interceptor",600,600),b=actor("c_interceptor",640,600);
        for(int i=0;i<29;i++){e seed=packet(Arrays.asList(a));seed.e=true;seed.a(700+i*10,600);seed.k();}
        NativeCommandChannel.Ticket ticket=m(true,1700,600,a,b);
        cases.add(map("caseId",name,"query",q(ticket),"setup","29 direct native seed packets before tracking these actors"));finish(name,a,b);
    }
    static void repairSplit() throws Exception {
        String name="A_mixed_repair_deferred_failure";observer.beginCase(name);
        y builder=actor("builder",680,1880),engineer=actor("combatEngineer",690,1880);am tank=fixture(ar.a("c_tank"),null);
        tank.eo=710;tank.ep=1880;tank.cu*=0.5f;
        NativeCommandChannel.Ticket ticket=send(req(NativeCommandChannel.Kind.REPAIR,false,0,0,tank.eh,null,builder,engineer),true);
        Object admitted=q(ticket);step(1,builder,engineer);Object split=q(ticket);
        int updates=0;while(engineer.av()>0&&updates<1200){step(1,engineer);updates++;}
        List<Object> evidence=observer.evidenceFor(ticket.request.requestId);Set<Object> facts=new LinkedHashSet<>();
        for(Object event:evidence)facts.add(((Map<?,?>)event).get("fact"));
        cases.add(map("caseId",name,"admitted",admitted,"afterOneUpdateEach",split,"end",q(ticket),"target",unit(tank),"updatesAfterFirst",updates,
            "queriedEvidenceCount",evidence.size(),"queriedFactKinds",facts));finish(name,builder,engineer,tank);
    }
    static void replacement() throws Exception {
        String name="B_known_request_replacement";observer.beginCase(name);y a=actor("c_interceptor",600,600);
        NativeCommandChannel.Ticket first=m(false,1000,600,a);Object before=q(first);Object beforeQueue=states(a);
        au oldObject=a.k(0);NativeCommandChannel.Ticket second=m(false,1400,600,a);boolean reused=oldObject==a.k(0);
        cases.add(map("caseId",name,"before",before,"beforeQueue",beforeQueue,"oldAfter",q(first),"newAfter",q(second),
            "sameWaypointObjectReused",reused,"identityUse","comparison is a negative test, not task identity algorithm"));finish(name,a);
    }
    static void invalidReplace() throws Exception {
        String name="replace_then_incompatible_new_task";observer.beginCase(name);
        y builder=actor("builder",680,1880),air=actor("c_interceptor",700,1880);
        NativeCommandChannel.Ticket old=m(false,1000,1880,builder,air);
        NativeCommandChannel.Ticket next=send(req(NativeCommandChannel.Kind.BUILD,false,720,1880,null,"landFactory",builder,air),true);
        cases.add(map("caseId",name,"old",q(old),"new",q(next)));finish(name,builder,air);
    }
    static void stopProgress() throws Exception {
        String name="explicit_stop_after_repair_progress";observer.beginCase(name);
        y engineer=actor("combatEngineer",690,1880);am tank=fixture(ar.a("c_tank"),null);tank.eo=710;tank.ep=1880;tank.cu*=0.5f;
        NativeCommandChannel.Ticket first=repair(engineer,tank);float initial=tank.cu;int progressUpdates=0;
        while(tank.cu==initial&&progressUpdates<500){step(1,engineer);progressUpdates++;}
        step(10,engineer);float hp=tank.cu;
        NativeCommandChannel.Ticket stop=send(req(NativeCommandChannel.Kind.STOP,false,0,0,null,null,engineer),true);step(100,engineer);
        cases.add(map("caseId",name,"repair",q(first),"stop",q(stop),"initialHP",initial,"updatesUntilProgress",progressUpdates,
            "hpAtStop",hp,"hpAfter100Updates",tank.cu));finish(name,engineer,tank);
    }
    static void noMove() throws Exception {
        String name="C_queue_disappeared_without_move";observer.beginCase(name);y landed=actor("experimentalGunshipLanded",640,600);
        NativeCommandChannel.Ticket ticket=m(false,1000,600,landed);Object admitted=q(ticket);step(500,landed);
        cases.add(map("caseId",name,"admitted",admitted,"end",q(ticket),"initialPoint",Arrays.asList(640,600)));finish(name,landed);
    }
    static void repeatSame() throws Exception {
        String name="identical_payload_distinct_native_allocations";observer.beginCase(name);y a=actor("c_interceptor",600,800);
        NativeCommandChannel.Ticket first=m(false,1000,800,a),second=m(true,1000,800,a);Object allocated=Arrays.asList(q(first),q(second));step(600,a);
        cases.add(map("caseId",name,"allocated",allocated,"firstEnd",q(first),"secondEnd",q(second)));finish(name,a);
    }
    static void ambiguousGap() throws Exception {
        String name="D_identical_state_after_unobserved_external_commands";observer.beginCase(name);y a=actor("c_interceptor",600,900);
        NativeCommandChannel.Ticket first=m(false,1100,900,a),second=m(true,1100,900,a);List<Map<String,Object>> before=NativeCommandLifecycleObserver.queue(a);
        observer.pauseCapture("deliberate test gap; caller source and native transitions not recorded");
        externalMove(false,1100,900,a);externalMove(true,1100,900,a);observer.drain();observer.resumeCapture();
        List<Map<String,Object>> after=NativeCommandLifecycleObserver.queue(a);step(600,a);
        cases.add(map("caseId",name,"sameQueuePayloadAcrossGap",json(before).equals(json(after)),"before",before,"after",after,
            "first",q(first),"second",q(second),"intervention","two original native packets; no fixture task-field write"));finish(name,a);
    }
    static void externalObserved() throws Exception {
        String name="observed_unregistered_native_interference";observer.beginCase(name);y a=actor("c_interceptor",600,600);
        NativeCommandChannel.Ticket first=m(false,1500,600,a);step(10,a);externalMove(false,500,800,a);observer.drain();step(100,a);
        cases.add(map("caseId",name,"old",q(first),"intervention","original cf.b/c packet without external request registration"));finish(name,a);
    }
    static void filteringProjection() throws Exception {
        String name="native_filter_duplicate_and_agent_projection";observer.beginCase(name);
        y own=actor("c_interceptor",600,600),foreign=actor("c_interceptor",640,600);
        com.corrodinggames.rts.game.n other=new com.corrodinggames.rts.game.e(1,false);other.r=1;foreign.b(other);
        NativeCommandChannel.Request request=req(NativeCommandChannel.Kind.MOVE,false,1000,600,null,null,own,foreign);
        NativeCommandChannel.Ticket ticket=send(request,true);String duplicate=null;int before=engine.cf.b.size();
        try{observer.submit(new NativeCommandChannel(engine,team),request);}catch(IllegalArgumentException ex){duplicate=ex.toString();}
        cases.add(map("caseId",name,"internal",q(ticket),"agentProjection",observer.queryAgent(request.requestId),"duplicateError",duplicate,
            "pendingBeforeDuplicate",before,"pendingAfterDuplicate",engine.cf.b.size()));finish(name,own,foreign);
    }
    interface Case { void run() throws Exception; }
    static void run(String name,Case experiment){try{experiment.run();}catch(Throwable ex){ex.printStackTrace();cases.add(map("caseId",name,"error",ex.toString()));}}
    public static void main(String[] args){try{
        S=Class.forName("com.corrodinggames.rts.game.units.a.s");android.os.Looper.a();l.aU=true;l.bb=true;l.aB=true;l.aJ=true;l.ck=new android.graphics.Point(1280,720);
        Class.forName("com.corrodinggames.rts.gameFramework.a.e").getField("c").set(null,Class.forName("com.corrodinggames.rts.gameFramework.a.f").getConstructor().newInstance());
        Class.forName("com.corrodinggames.rts.gameFramework.am").getField("a").set(null,Class.forName("com.corrodinggames.rts.gameFramework.av").getConstructor().newInstance());
        engine=l.a(new ServerContext(),null);l.aW=true;team=new com.corrodinggames.rts.game.e(0,false);team.r=0;team.o=RICH;engine.bs=team;engine.cf.a();
        channel=new NativeCommandChannel(engine,team);observer=new NativeCommandLifecycleObserver(engine,"B02-isolated-world-1",!Boolean.getBoolean("b02.control"));
        run("held",B02LifecycleProbe::held);run("capacity",B02LifecycleProbe::capacity);run("repair",B02LifecycleProbe::repairSplit);
        run("replacement",B02LifecycleProbe::replacement);run("invalidReplace",B02LifecycleProbe::invalidReplace);run("stop",B02LifecycleProbe::stopProgress);
        run("noMove",B02LifecycleProbe::noMove);run("repeat",B02LifecycleProbe::repeatSame);run("gap",B02LifecycleProbe::ambiguousGap);
        run("external",B02LifecycleProbe::externalObserved);run("filter",B02LifecycleProbe::filteringProjection);
        Path result=Paths.get(args[0]);observer.writeEvents(Paths.get(args[1]));
        Files.writeString(result,json(map("round","B-02","version",engine.u(),"instrumented",observer.instrumented,"cases",cases,"physicalResults",physical,
            "observerFault",observer.fault,"hookFailures",NativeCommandLifecycleHooks.failures,"eventCount",observer.events.size(),
            "rootCases",11,"E4Cases",0,"scope","original local controller and individual native unit updates; no full engine tick/network/desktop; fixtures for initial actors, placement and HP"))+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
        System.out.println("B02_RECORDED roots="+cases.size()+" events="+observer.events.size()+" fault="+observer.fault);System.exit(0);
    }catch(Throwable ex){ex.printStackTrace();System.exit(1);}}
}

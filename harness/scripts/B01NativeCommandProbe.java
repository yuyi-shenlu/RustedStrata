import android.content.ServerContext;
import com.corrodinggames.rts.game.units.*;
import com.corrodinggames.rts.gameFramework.e;
import com.corrodinggames.rts.gameFramework.l;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import static java.util.Arrays.asList;

/** Frozen engine controller plus bounded local unit updates; no engine/network/match acceptance. */
public class B01NativeCommandProbe extends A03NativeProbe {
    static NativeCommandChannel channel;
    static int serial;
    static List<Object> traces=new ArrayList<>();
    static List<Long> ids(am... actors) { List<Long> out=new ArrayList<>();for(am a:actors)out.add(a.eh);return out; }
    static y actor(String type,float x,float yy) { y u=(y)fixture(ar.a(type),null);u.eo=x;u.ep=yy;return u; }
    static NativeCommandChannel.Request request(List<Long> ids,NativeCommandChannel.Kind kind,boolean append,
            float x,float yy,Long target,String arg,int tech) {
        return new NativeCommandChannel.Request("B01-"+(++serial),ids,kind,
            append?NativeCommandChannel.QueuePolicy.APPEND:NativeCommandChannel.QueuePolicy.REPLACE,x,yy,target,arg,tech);
    }
    static NativeCommandChannel.Ticket issue(NativeCommandChannel.Request request) throws Exception {
        NativeCommandChannel.Ticket t=channel.submit(request);
        Map<String,Object> trace=map("submission",channel.submitted(t),"beforeController",channel.observe(t,"before_controller"));
        engine.cf.c();
        trace.put("afterController",channel.observe(t,"after_controller")); traces.add(trace);return t;
    }
    static NativeCommandChannel.Ticket move(boolean append,float x,float yy,am... actors) throws Exception {
        return issue(request(ids(actors),NativeCommandChannel.Kind.MOVE,append,x,yy,null,null,0));
    }
    static NativeCommandChannel.Ticket stop(am... actors) throws Exception {
        return issue(request(ids(actors),NativeCommandChannel.Kind.STOP,false,0,0,null,null,0));
    }
    static void updates(int count,y... actors) { for(int i=0;i<count;i++)for(y u:actors)u.a(1f); }
    static Object observed(NativeCommandChannel.Ticket t,String phase) throws Exception { return channel.observe(t,phase); }
    static Object batch() throws Exception {
        y a=actor("c_interceptor",600,600),b=actor("c_interceptor",640,600);
        NativeCommandChannel.Ticket first=move(false,800,600,a,b),append=move(true,1000,600,a,b);
        Object appended=observed(append,"two_tasks");
        NativeCommandChannel.Ticket replace=move(false,900,600,a,b); Object replaced=observed(replace,"one_replacement_task");
        updates(500,a,b); Object arrived=observed(replace,"after_500_native_updates");
        NativeCommandChannel.Ticket again=move(false,1600,600,a,b);updates(10,a,b); Object moving=observed(again,"moving_before_stop");
        NativeCommandChannel.Ticket stopped=stop(a,b);updates(100,a,b); Object afterStop=observed(stopped,"100_updates_after_stop");
        NativeCommandChannel.Ticket stance=issue(request(ids(a,b),NativeCommandChannel.Kind.SET_ATTACK_MODE,false,0,0,null,"holdFire",0));
        Object result=map("caseId","batch_append_replace_move_stop_stance","first",first.request.requestId,
            "append",appended,"replace",replaced,"arrived",arrived,"moving",moving,"afterStop",afterStop,
            "stance",observed(stance,"hold_fire"),"controlledInterruptions",asList(
                map("requestId",first.request.requestId,"interruptedBy",replace.request.requestId,"reason","replace clears pending waypoints"),
                map("requestId",append.request.requestId,"interruptedBy",replace.request.requestId,"reason","replace clears pending waypoints"),
                map("requestId",again.request.requestId,"interruptedBy",stopped.request.requestId,"reason","explicit stop before arrival")));
        a.ci();b.ci();return result;
    }
    static Object mixedRepair() throws Exception {
        y builder=actor("builder",680,1880),engineer=actor("combatEngineer",690,1880);
        am tank=fixture(ar.a("c_tank"),null);tank.eo=710;tank.ep=1880;tank.cu*=0.5f;
        float initial=tank.cu;
        NativeCommandChannel.Ticket repair=issue(request(ids(builder,engineer),NativeCommandChannel.Kind.REPAIR,false,0,0,tank.eh,null,0));
        Object admitted=observed(repair,"after_packet_before_updates");updates(1,builder,engineer);
        Object split=observed(repair,"one_update_each");int count=0;
        while(engineer.av()>0&&count<4000){updates(1,engineer);count++;}
        Object completed=map("observation",observed(repair,"repair_end"),"target",unit(tank),"updatesAfterFirst",count);
        tank.cu=initial;
        NativeCommandChannel.Ticket second=issue(request(ids(engineer),NativeCommandChannel.Kind.REPAIR,false,0,0,tank.eh,null,0));
        updates(10,engineer);float atStop=tank.cu;NativeCommandChannel.Ticket stopped=stop(engineer);updates(100,engineer);
        Object result=map("caseId","mixed_repair_deferred_failure_and_stop","repairCompatible",asList(builder.a(tank),engineer.a(tank)),
            "initialHP",initial,"maxHP",tank.cv,"admitted",admitted,"split",split,"completed",completed,
            "stopped",observed(stopped,"repair_interrupted"),"hpAtStop",atStop,"targetAfterStop",unit(tank),
            "controlledInterruption",map("requestId",second.request.requestId,"interruptedBy",stopped.request.requestId));
        builder.ci();engineer.ci();tank.ci();return result;
    }
    static Object appendedExecution() throws Exception {
        y a=actor("c_interceptor",600,800),b=actor("c_interceptor",640,800);
        NativeCommandChannel.Ticket first=move(false,800,800,a,b),second=move(true,1100,800,a,b);
        List<Object> transitions=new ArrayList<>();int lastA=a.av(),lastB=b.av();
        transitions.add(map("localUpdate",0,"observation",observed(second,"two_tasks")));
        for(int step=1;step<=800&&(a.av()>0||b.av()>0);step++) {
            updates(1,a,b);
            if(a.av()!=lastA||b.av()!=lastB) {
                transitions.add(map("localUpdate",step,"observation",observed(second,"queue_transition")));
                lastA=a.av();lastB=b.av();
            }
        }
        Object result=map("caseId","appended_tasks_execute_in_order","firstRequestId",first.request.requestId,
            "secondRequestId",second.request.requestId,"transitions",transitions,"end",observed(second,"sequential_move_end"));
        a.ci();b.ci();return result;
    }
    static Object mixedMove() throws Exception {
        y air=actor("c_interceptor",600,600),landed=actor("experimentalGunshipLanded",640,600);
        NativeCommandChannel.Ticket t=move(false,1000,600,air,landed);Object before=observed(t,"before_unit_updates");
        updates(500,air,landed);Object after=observed(t,"after_500_unit_updates");
        Object result=map("caseId","mixed_move_physical_capability","before",before,"after",after,
            "initialLandedPoint",asList(640,600));air.ci();landed.ci();return result;
    }
    static Object nativeFiltering() throws Exception {
        y own=actor("c_interceptor",600,600),foreign=actor("c_interceptor",640,600),dead=actor("c_interceptor",680,600);
        com.corrodinggames.rts.game.n other=new com.corrodinggames.rts.game.e(1,false);other.r=1;foreign.b(other);
        am tree=fixture(ar.a("tree"),null);long missing=Long.MAX_VALUE-1;
        List<Long> selectors=asList(own.eh,foreign.eh,dead.eh,tree.eh,missing,own.eh);
        NativeCommandChannel.Ticket t=channel.submit(request(selectors,NativeCommandChannel.Kind.MOVE,false,1000,600,null,null,0));
        Object before=channel.submitted(t);dead.bV=true;
        engine.cf.c();Object after=observed(t,"after_native_filters");
        traces.add(map("submission",before,"afterController",after));
        Object result=map("caseId","native_filters_and_selector_resolution","own",own.eh,"foreign",foreign.eh,"deadAfterSubmission",dead.eh,
            "nonOrderable",tree.eh,"missing",missing,"submission",before,"after",after);
        own.ci();foreign.ci();dead.ci();tree.ci();return result;
    }
    static Object saturation() throws Exception {
        y full=actor("c_interceptor",600,600),empty=actor("c_interceptor",640,600);
        for(int i=0;i<29;i++){e seed=packet(asList(full));seed.e=true;seed.a(700+i*10,600);seed.k();}
        Object before=asList(unit(full),unit(empty));
        NativeCommandChannel.Ticket t=move(true,1700,600,full,empty);
        Object result=map("caseId","batch_queue_saturation","setup","29 direct native seed packets; test packet uses controller",
            "before",before,"after",observed(t,"one_full_one_empty"));full.ci();empty.ci();return result;
    }
    static Object invalidReplacement() throws Exception {
        y builder=actor("builder",680,1880),air=actor("c_interceptor",700,1880);
        NativeCommandChannel.Ticket old=move(false,1000,1880,builder,air);
        NativeCommandChannel.Ticket build=issue(request(ids(builder,air),NativeCommandChannel.Kind.BUILD,false,720,1880,null,"landFactory",1));
        Object result=map("caseId","replace_clears_before_subject_build_validation","oldRequestId",old.request.requestId,
            "build",observed(build,"builder_accepts_air_rejects"));builder.ci();air.ci();return result;
    }
    static Object stopProduction() throws Exception {
        y factory=actor("landFactory",900,900);team.o=10000;
        am passive=fixture(ar.a("c_tank"),null);factory.R=passive;
        Object action=findAction(factory,"u_builder");am.class.getMethod("a",S,boolean.class).invoke(factory,action,false);
        int before=queued(factory);double money=team.o;
        Object passiveBefore=factory.R.eh;
        NativeCommandChannel.Ticket t=stop(factory);
        Object result=map("caseId","stop_preserves_production","setup","original production handler u_builder; no production updates",
            "queueBefore",before,"queueAfter",queued(factory),"creditsBeforeStop",money,"creditsAfterStop",team.o,
            "passiveTargetBefore",passiveBefore,"stop",observed(t,"after_stop"));factory.ci();passive.ci();return result;
    }
    static Object inputFailures() throws Exception {
        y actor=actor("c_interceptor",600,600);List<Object> rejected=new ArrayList<>();
        for(NativeCommandChannel.Request r:asList(
            request(ids(actor),NativeCommandChannel.Kind.MOVE,false,Float.NaN,600,null,null,0),
            request(ids(actor),NativeCommandChannel.Kind.SET_ATTACK_MODE,false,0,0,null,"mixed",0),
            request(ids(actor),NativeCommandChannel.Kind.STOP,true,0,0,null,null,0),
            request(Collections.emptyList(),NativeCommandChannel.Kind.MOVE,false,800,600,null,null,0))) {
            int before=engine.cf.b.size();String error=null;
            try{channel.submit(r);}catch(IllegalArgumentException ex){error=ex.toString();}
            rejected.add(map("kind",r.kind.name(),"error",error,"pendingBefore",before,"pendingAfter",engine.cf.b.size()));
        }
        NativeCommandChannel.Ticket t=move(false,800,600,actor);int before=engine.cf.b.size();String duplicate=null;
        try{channel.submit(t.request);}catch(IllegalArgumentException ex){duplicate=ex.toString();}
        int afterDuplicate=engine.cf.b.size();
        NativeCommandChannel.Ticket stance=issue(request(ids(actor),NativeCommandChannel.Kind.SET_ATTACK_MODE,false,0,0,null,"holdFire",0));
        NativeCommandChannel.Ticket unresolved=issue(request(asList(Long.MAX_VALUE-2),NativeCommandChannel.Kind.MOVE,false,800,600,null,null,0));
        Object result=map("caseId","structural_rejection_no_empty_packet","rejections",rejected,"duplicateError",duplicate,
            "pendingBeforeDuplicate",before,"pendingAfterDuplicate",afterDuplicate,"stanceKeepsMove",observed(stance,"stance_without_queue_reset"),
            "unresolvedSubmission",channel.submitted(unresolved));actor.ci();return result;
    }
    interface Experiment { Object run() throws Exception; }
    static void record(List<Object> cases,String name,Experiment experiment) {
        try{cases.add(experiment.run());}catch(Throwable ex){cases.add(map("caseId",name,"error",ex.toString()));ex.printStackTrace();}
    }
    public static void main(String[] args) { try {
        S=Class.forName("com.corrodinggames.rts.game.units.a.s");android.os.Looper.a();
        l.aU=true;l.bb=true;l.aB=true;l.aJ=true;l.ck=new android.graphics.Point(1280,720);
        Class.forName("com.corrodinggames.rts.gameFramework.a.e").getField("c").set(null,Class.forName("com.corrodinggames.rts.gameFramework.a.f").getConstructor().newInstance());
        Class.forName("com.corrodinggames.rts.gameFramework.am").getField("a").set(null,Class.forName("com.corrodinggames.rts.gameFramework.av").getConstructor().newInstance());
        engine=l.a(new ServerContext(),null);l.aW=true;team=new com.corrodinggames.rts.game.e(0,false);team.r=0;team.o=RICH;engine.bs=team;
        engine.cf.a();channel=new NativeCommandChannel(engine,team);List<Object> cases=new ArrayList<>();
        record(cases,"batch",B01NativeCommandProbe::batch);record(cases,"appendedExecution",B01NativeCommandProbe::appendedExecution);
        record(cases,"mixedRepair",B01NativeCommandProbe::mixedRepair);
        record(cases,"mixedMove",B01NativeCommandProbe::mixedMove);record(cases,"nativeFiltering",B01NativeCommandProbe::nativeFiltering);
        record(cases,"saturation",B01NativeCommandProbe::saturation);record(cases,"invalidReplacement",B01NativeCommandProbe::invalidReplacement);
        record(cases,"stopProduction",B01NativeCommandProbe::stopProduction);record(cases,"inputFailures",B01NativeCommandProbe::inputFailures);
        Files.writeString(Paths.get(args[0]),json(map("round","B-01","version",engine.u(),"engineFrame",engine.bx,
            "scope","frozen original controller cf.b/c -> e.k -> individual original y.a(1) updates; menu1 fixture; no full engine tick/network/desktop/match",
            "nativeJarModified",false,"cases",cases,"commandTraces",traces,"E4Cases",0))+"\n",StandardCharsets.UTF_8);
        System.out.println("B01_NATIVE_RECORDED cases="+cases.size()+" commands="+traces.size());System.exit(0);
    }catch(Throwable ex){ex.printStackTrace();System.exit(1);} }
}

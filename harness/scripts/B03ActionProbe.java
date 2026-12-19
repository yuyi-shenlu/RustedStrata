import android.content.ServerContext;
import android.graphics.PointF;
import com.corrodinggames.rts.game.units.*;
import com.corrodinggames.rts.game.units.custom.j;
import com.corrodinggames.rts.gameFramework.l;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** New channel calls only. Initial units/resources/positions are isolated fixtures, not acquisitions. */
public final class B03ActionProbe extends A03NativeProbe {
    static NativeCommandLifecycleObserver observer;static NativeActionChannel channel;
    static List<Object> cases=new ArrayList<>(),physical=new ArrayList<>();static int serial,tick;
    static String send(am u,String id,boolean cancel,PointF point,boolean drain)throws Exception {
        String rid="B03-"+(++serial);channel.submit(new NativeActionChannel.Request(rid,observer.worldEpoch,u.eh,id,point,null,cancel));
        if(drain)observer.drain();return rid;
    }
    static Map<String,Object> snap(am actor)throws Exception {
        Map<String,Object> row=channel.snapshot(actor);for(Object o:(List<?>)row.get("queue"))((Map<?,?>)o).remove("diagnosticItemToken");return row;
    }
    static Object query(String id){return observer.queryInternal(id);}
    static void finish(String name,am... actors)throws Exception {
        List<Object> units=new ArrayList<>();for(am a:actors)units.add(snap(a));physical.add(map("caseId",name,"units",units,"credits",team.o));
    }
    static int advance(am actor,int max)throws Exception {int steps=0;while(queued(actor)>0&&steps<max){observer.update((y)actor,10f);steps++;}return steps;}
    static void discovery()throws Exception {
        observer.beginCase("dynamic_actor_scope");team.o=100000;am land=fixture(ar.a("landFactory"),null),air=fixture(ar.a("airFactory"),null),sea=fixture(ar.a("seaFactory"),null);
        List<Object> menus=List.of(channel.discover(land.eh),channel.discover(air.eh),channel.discover(sea.eh));
        String id=send(land,"110",false,null,false);Object held=query(id);Object before=snap(land);observer.drain();Object after=snap(land);
        cases.add(map("caseId","dynamic_actor_scope","menus",menus,"held",held,"beforeDrain",before,"afterDrain",after,"query",query(id)));
        finish("dynamic_actor_scope",land,air,sea);
    }
    static void production(String factory)throws Exception {
        String name="production_"+factory;observer.beginCase(name);am actor=fixture(ar.a(factory),null);team.o=1400;Set<am> before=live();
        String id=send(actor,"u_mechArtillery",false,null,true);Object enqueued=snap(actor);observer.update((y)actor,10f);channel.sample(id,"after_first_queue_progress");Object progress=snap(actor);int steps=advance(actor,10000);
        List<Object> products=new ArrayList<>();for(am u:live())if(!before.contains(u))products.add(snap(u));channel.sample(id,"after_bounded_production_updates");
        cases.add(map("caseId",name,"requestId",id,"enqueued",enqueued,"progress",progress,"stepsOf10",steps,"after",snap(actor),"created",products,"query",query(id)));
        finish(name,actor);
    }
    static void insufficient()throws Exception {
        observer.beginCase("insufficient_and_dispatch_race");am actor=fixture(ar.a("mechFactory"),null);team.o=1399;
        String low=send(actor,"u_mechArtillery",false,null,true);Object lowResult=query(low);
        team.o=1400;String raced=send(actor,"u_mechArtillery",false,null,false);Object submitted=query(raced);team.o=1399;observer.drain();
        cases.add(map("caseId","insufficient_and_dispatch_race","low",lowResult,"racedSubmitted",submitted,"racedAfter",query(raced),"actor",snap(actor)));
        finish("insufficient_and_dispatch_race",actor);
    }
    static void cancellation()throws Exception {
        observer.beginCase("native_cancel_refund_and_repeat");am actor=fixture(ar.a("mechFactory"),null);team.o=2800;
        String first=send(actor,"u_mechArtillery",false,null,true),second=send(actor,"u_mechArtillery",false,null,true);
        Object before=snap(actor);String cancel=send(actor,"u_mechArtillery",true,null,true);Object after=snap(actor);int steps=advance(actor,10000);
        cases.add(map("caseId","native_cancel_refund_and_repeat","beforeCancel",before,"afterCancel",after,"stepsOf10",steps,
            "first",query(first),"second",query(second),"cancel",query(cancel),"afterProduction",snap(actor),"incomeTicks",0));finish("native_cancel_refund_and_repeat",actor);
    }
    static void noncancel()throws Exception {
        observer.beginCase("player_cancel_denied");am actor=fixture(ar.a("aaBeamGunship"),null);team.o=100000;
        String action="aaBeamGunship_afterburn_0";String request=send(actor,action,false,null,true);Object before=snap(actor);
        String denied=send(actor,action,true,null,true);cases.add(map("caseId","player_cancel_denied","menu",channel.discover(actor.eh),"before",before,"after",snap(actor),"request",query(request),"cancel",query(denied)));
        finish("player_cancel_denied",actor);
    }
    static void upgrade()throws Exception {
        observer.beginCase("upgrade_dynamic_menu");am actor=fixture(ar.a("landFactory"),null);team.o=2000;
        Object before=channel.discover(actor.eh);String id=send(actor,"110",false,null,true);Object queued=snap(actor);int steps=advance(actor,10000);channel.sample(id,"after_upgrade");
        cases.add(map("caseId","upgrade_dynamic_menu","beforeMenu",before,"queued",queued,"stepsOf10",steps,"after",snap(actor),"afterMenu",channel.discover(actor.eh),"query",query(id)));
        finish("upgrade_dynamic_menu",actor);
    }
    static void mode()throws Exception {
        observer.beginCase("submarine_request_vs_physical");am actor=fixture(ar.a("attackSubmarine"),null);team.o=100000;
        boolean water=false;for(int x=100;x<4000&&!water;x+=80)for(int yy=100;yy<4000&&!water;yy+=80){actor.eo=x;actor.ep=yy;water=actor.cJ();}
        if(!water)throw new IllegalStateException("no water fixture coordinate");
        String surface=send(actor,"151",false,null,true);for(int i=0;i<300;i++)actor.getClass().getMethod("s",float.class).invoke(actor,1f);
        Object before=snap(actor);String dive=send(actor,"152",false,null,true);Object immediate=snap(actor);channel.sample(dive,"request_before_height_updates");
        for(int i=0;i<300;i++)actor.getClass().getMethod("s",float.class).invoke(actor,1f);channel.sample(dive,"after_300_native_height_updates");
        cases.add(map("caseId","submarine_request_vs_physical","before",before,"immediate",immediate,"after",snap(actor),"surface",query(surface),"dive",query(dive)));
        finish("submarine_request_vs_physical",actor);
    }
    static void blinkCase()throws Exception {
        observer.beginCase("blink_point_and_projectile");am actor=fixture(ar.a("experimentalGunship"),null);team.o=20000;Object locked=channel.discover(actor.eh);
        String unlock=send(actor,"_19",false,null,true);int unlockSteps=advance(actor,2000);Object unlocked=channel.discover(actor.eh);
        String id=send(actor,"_20",false,new PointF(1300,900),true);Object afterPacket=snap(actor);int steps=advance(actor,2000);Object afterQueue=snap(actor);channel.sample(id,"queue_finished_before_projectile_update");
        List<Object> projectiles=new ArrayList<>();for(Object raw:com.corrodinggames.rts.gameFramework.w.er.toArray())if(raw instanceof com.corrodinggames.rts.game.f){
            com.corrodinggames.rts.game.f p=(com.corrodinggames.rts.game.f)raw;if(p.j==actor){projectiles.add(map("id",Long.toString(p.eh),"before",Arrays.asList(p.eo,p.ep)));p.a(1f);}}
        channel.sample(id,"after_owned_native_projectile_updates");
        cases.add(map("caseId","blink_point_and_projectile","beforeUnlock",locked,"unlock",query(unlock),"unlockSteps",unlockSteps,"afterUnlock",unlocked,
            "afterPacket",afterPacket,"stepsOf10",steps,"afterQueue",afterQueue,"projectiles",projectiles,"afterProjectile",snap(actor),"query",query(id)));
        finish("blink_point_and_projectile",actor);
    }
    static String configId(am u,String config)throws Exception {for(Object a:u.N())if(a instanceof com.corrodinggames.rts.game.units.custom.a.g){Object d=a.getClass().getField("a").get(a);if(config.equals(d.getClass().getField("c").get(d)))return call(a,"O").toString();}throw new IllegalArgumentException(config);}
    static List<j> children(j parent){List<j> out=new ArrayList<>();if(parent.C!=null)for(Object a:parent.C)if(a instanceof j)out.add((j)a);return out;}
    static void spiderUpdate(j parent){observer.update(parent,1f);for(j child:new ArrayList<>(children(parent)))observer.update(child,1f);j.a(1f,tick++);}
    static void module()throws Exception {
        observer.beginCase("real_attachment_delegation");team.o=10000;j parent=(j)fixture(ar.a("modularSpider"),null);spiderUpdate(parent);
        String choose=send(parent,configId(parent,"selectSlot1"),false,null,true);spiderUpdate(parent);Object menu=channel.discover(parent.eh);
        com.corrodinggames.rts.gameFramework.utility.m raw=new com.corrodinggames.rts.gameFramework.utility.m();com.corrodinggames.rts.game.units.custom.b.m.a(parent,raw,false);
        String build=null;for(Object wrap:raw){Object action=wrap.getClass().getField("a").get(wrap);Object data=action.getClass().getField("a").get(action);if("buildSmallLaser".equals(data.getClass().getField("c").get(data)))build=call(action,"O").toString();}
        if(build==null)throw new IllegalStateException("no selected delegated build");String install=send(parent,build,false,null,true);Object submitted=query(install);spiderUpdate(parent);
        Object started=query(install);int steps=0;while(children(parent).get(0).cm<1&&steps<2500){spiderUpdate(parent);steps++;}channel.sample(install,"module_constructed");
        List<Object> slots=new ArrayList<>();for(j child:children(parent))slots.add(snap(child));
        cases.add(map("caseId","real_attachment_delegation","children",children(parent).size(),"delegatedMenu",menu,"choose",query(choose),"installSubmitted",submitted,"installStarted",started,"after",query(install),"constructionUpdates",steps,"slots",slots,"parentSpeed",parent.z()));
        finish("real_attachment_delegation",parent);
    }
    static void boundaries()throws Exception {
        observer.beginCase("parameter_scope_and_visibility");am actor=fixture(ar.a("mechFactory"),null),target=fixture(ar.a("c_tank"),null);team.o=1400;
        String missing=send(actor,"_20",false,new PointF(1300,900),true);String targetId="B03-"+(++serial);
        channel.submit(new NativeActionChannel.Request(targetId,observer.worldEpoch,actor.eh,"u_mechArtillery",null,target.eh,false));
        String id=send(actor,"u_mechArtillery",false,null,true);String duplicate=null,wrongWorld=null;
        try{channel.submit(new NativeActionChannel.Request(id,observer.worldEpoch,actor.eh,"u_mechArtillery",null,null,false));}catch(Exception ex){duplicate=ex.getMessage();}
        try{channel.submit(new NativeActionChannel.Request("wrong","old-world",actor.eh,"u_mechArtillery",null,null,false));}catch(Exception ex){wrongWorld=ex.getMessage();}
        Object before=query(id);observer.pauseCapture("controlled diagnostic coverage gap");observer.resumeCapture();int steps=advance(actor,10000);
        cases.add(map("caseId","parameter_scope_and_visibility","missing",query(missing),"targetGap",query(targetId),"beforeGap",before,"afterGap",query(id),"stepsOf10",steps,
            "safeProjection",observer.queryAgent(id),"duplicate",duplicate,"wrongWorld",wrongWorld));finish("parameter_scope_and_visibility",actor);
    }
    static void external()throws Exception {
        observer.beginCase("unregistered_cancel_and_native_control_filter");am actor=fixture(ar.a("landFactory"),null);team.o=10000;
        String id=send(actor,"110",false,null,true);Object before=snap(actor);Object action=findAction(actor,"110");
        com.corrodinggames.rts.gameFramework.e packet=engine.cf.b(team);packet.p=team;packet.a(new ArrayList<y>(List.of((y)actor)));packet.g=true;
        Object aid=call(action,"z");com.corrodinggames.rts.gameFramework.e.class.getMethod("a",aid.getClass(),PointF.class,am.class).invoke(packet,aid,null,null);observer.drain();
        am foreign=fixture(ar.a("landFactory"),null);com.corrodinggames.rts.game.n other=new com.corrodinggames.rts.game.e(1,false);other.r=1;other.o=10000;foreign.b(other);
        String filtered=send(foreign,"110",false,null,true);
        cases.add(map("caseId","unregistered_cancel_and_native_control_filter","before",before,"after",snap(actor),"old",query(id),"oldEvidence",observer.evidenceFor(id),"filtered",query(filtered),"foreign",snap(foreign)));
        finish("unregistered_cancel_and_native_control_filter",actor,foreign);
    }
    static void diagnosticFault()throws Exception {
        observer.beginCase("diagnostic_fault_is_persistent");observer.coverageFault("intentional observer fault; not a native game failure");
        am actor=fixture(ar.a("landFactory"),null);team.o=2000;String id=send(actor,"110",false,null,true);int steps=advance(actor,10000);
        cases.add(map("caseId","diagnostic_fault_is_persistent","stepsOf10",steps,"after",snap(actor),"query",query(id),"evidence",observer.evidenceFor(id)));
        finish("diagnostic_fault_is_persistent",actor);
    }
    static void faultProduct()throws Exception {
        observer.beginCase("diagnostic_fault_product_creation");observer.coverageFault("intentional persistent fault before real production");
        am actor=fixture(ar.a("mechFactory"),null);team.o=1400;Set<am> before=live();String id=send(actor,"u_mechArtillery",false,null,true);Object enqueued=snap(actor);int steps=advance(actor,10000);
        List<Object> products=new ArrayList<>();for(am u:live())if(!before.contains(u))products.add(snap(u));
        cases.add(map("caseId","diagnostic_fault_product_creation","enqueued",enqueued,"stepsOf10",steps,"products",products,"query",query(id),"retainedOrigins",channel.itemOrigins.size()));
        finish("diagnostic_fault_product_creation",actor);
    }
    interface Case {void run()throws Exception;}
    static void run(String name,Case c){try{c.run();}catch(Throwable ex){ex.printStackTrace();cases.add(map("caseId",name,"error",ex.toString()));}}
    public static void main(String[] args){try{
        S=Class.forName("com.corrodinggames.rts.game.units.a.s");android.os.Looper.a();l.aU=true;l.bb=true;l.aB=true;l.aJ=true;l.ck=new android.graphics.Point(1280,720);
        Class.forName("com.corrodinggames.rts.gameFramework.a.e").getField("c").set(null,Class.forName("com.corrodinggames.rts.gameFramework.a.f").getConstructor().newInstance());
        Class.forName("com.corrodinggames.rts.gameFramework.am").getField("a").set(null,Class.forName("com.corrodinggames.rts.gameFramework.av").getConstructor().newInstance());
        engine=l.a(new ServerContext(),null);l.aW=true;team=new com.corrodinggames.rts.game.e(0,false);team.r=0;team.o=RICH;engine.bs=team;engine.cf.a();
        observer=new NativeCommandLifecycleObserver(engine,"B03-isolated-world-1",!Boolean.getBoolean("b02.control"));channel=new NativeActionChannel(engine,team,observer);
        if(Boolean.getBoolean("b03.faultOnly")){run("faultProduct",B03ActionProbe::faultProduct);}else{
        run("discovery",B03ActionProbe::discovery);run("boundaries",B03ActionProbe::boundaries);run("production_mechFactory",()->production("mechFactory"));run("production_mechFactoryT2",()->production("mechFactoryT2"));
        run("funds",B03ActionProbe::insufficient);run("cancel",B03ActionProbe::cancellation);run("deny",B03ActionProbe::noncancel);run("upgrade",B03ActionProbe::upgrade);
        run("mode",B03ActionProbe::mode);run("blink",B03ActionProbe::blinkCase);run("module",B03ActionProbe::module);
        run("external",B03ActionProbe::external);run("fault",B03ActionProbe::diagnosticFault);
        }
        observer.writeEvents(Paths.get(args[1]));Files.writeString(Paths.get(args[0]),json(map("round","B-03","version",engine.u(),"instrumented",observer.instrumented,"cases",cases,"physicalResults",physical,
            "observerFault",observer.fault,"hookFailures",NativeCommandLifecycleHooks.failures,"events",observer.events.size(),"requests",observer.requests.size(),"rootCases",cases.size(),
            "retainedItemTokens",channel.itemTokens.size(),"retainedOriginEntries",channel.itemOrigins.size(),
            "scope","native local controller, individual unit/height/projectile updates and original custom event flush; no full tick, network or E4"))+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);
        System.out.println("B03_RECORDED cases="+cases.size()+" events="+observer.events.size()+" fault="+observer.fault);System.exit(0);
    }catch(Throwable ex){ex.printStackTrace();System.exit(1);}}
}

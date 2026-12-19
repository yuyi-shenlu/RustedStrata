import android.content.ServerContext;
import com.corrodinggames.rts.game.units.am;
import com.corrodinggames.rts.game.units.ar;
import com.corrodinggames.rts.game.units.as;
import com.corrodinggames.rts.game.units.au;
import com.corrodinggames.rts.game.units.y;
import com.corrodinggames.rts.gameFramework.e;
import com.corrodinggames.rts.gameFramework.l;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Observe native packets and physical mode updates without driving a desktop match. */
public class A03NativeProbe extends A02ActionProbe {
    static l engine;
    static Object invoke(am u,String name)throws Exception{return am.class.getMethod(name).invoke(u);}
    static Map<String,Object> unit(am u){
        Map<String,Object> row=map("id",u.eh,"type",u.r().i(),"team",u.bX.k,"alliance",u.bX.r,"x",u.eo,"y",u.ep,"height",u.eq,"movement",u.h().name(),"hp",u.cu,"complete",u.cm,"dead",u.bV);
        if(u instanceof y){y orderable=(y)u;List<Object> queue=new ArrayList<>();
            for(int i=0;i<orderable.av();i++){au w=orderable.k(i);queue.add(map("kind",w.d().name(),"x",w.g(),"y",w.h(),"target",w.i()==null?null:w.i().eh,"buildType",typeId(w.a()),"tech",w.b()));}
            row.put("waypoints",queue);row.put("waypointCount",orderable.av());
        }
        return row;
    }
    static e packet(List<y> units){e command=new e(engine.cf);command.i=team;command.p=team;command.a(new ArrayList<y>(units));return command;}
    static Object batch()throws Exception{
        y a=(y)fixture(ar.a("c_interceptor"),null),b=(y)fixture(ar.a("c_interceptor"),null);
        a.eo=600;a.ep=600;b.eo=640;b.ep=600;
        List<y> selected=Arrays.asList(a,b);List<Object> stages=new ArrayList<>();
        e move=packet(selected);move.a(800,600);move.k();
        stages.add(map("stage","one_native_packet_two_recipients","units",Arrays.asList(unit(a),unit(b))));
        e append=packet(selected);append.e=true;append.a(1000,600);append.k();
        stages.add(map("stage","append_e_true","units",Arrays.asList(unit(a),unit(b))));
        e override=packet(selected);override.a(900,600);override.k();
        stages.add(map("stage","replace_two_pending_e_false","units",Arrays.asList(unit(a),unit(b))));
        e appendAgain=packet(selected);appendAgain.e=true;appendAgain.a(1000,600);appendAgain.k();
        for(int i=0;i<500;i++){a.a(1f);b.a(1f);}
        stages.add(map("stage","500_single_unit_native_updates","units",Arrays.asList(unit(a),unit(b))));
        e replace=packet(selected);replace.a(900,900);replace.k();
        stages.add(map("stage","replace_e_false","units",Arrays.asList(unit(a),unit(b))));
        e stop=packet(selected);stop.h();stop.k();
        stages.add(map("stage","stop_o_true","units",Arrays.asList(unit(a),unit(b))));
        Class<?> stance=Class.forName("com.corrodinggames.rts.game.units.a");Object hold=null;
        for(Object value:stance.getEnumConstants())if(((Enum<?>)value).name().equals("holdFire"))hold=value;
        e stanceCommand=packet(selected);e.class.getMethod("a",stance).invoke(stanceCommand,hold);stanceCommand.k();
        stages.add(map("stage","batch_attack_stance_holdFire","stanceA",a.P.name(),"stanceB",b.P.name()));
        y bounded=(y)fixture(ar.a("c_interceptor"),null);
        for(int i=0;i<35;i++){e command=packet(Arrays.asList(bounded));command.e=true;command.a(600+i*10,800);command.k();}
        stages.add(map("stage","35_appends_without_updates","unit",unit(bounded)));
        y outsider=(y)fixture(ar.a("c_tank"),null);outsider.b(new com.corrodinggames.rts.game.e(1,false));
        e denied=packet(Arrays.asList(outsider));denied.a(1200,1200);denied.k();
        stages.add(map("stage","foreign_team_rejected","unit",unit(outsider)));
        return map("caseId","native_batch_append_replace_stop","scope","packet.k plus individual native updates; not full engine ticks or match","stages",stages);
    }
    static Object modes(String name)throws Exception{
        am u=fixture(ar.a(name),null);List<Object> stages=new ArrayList<>();
        {
            boolean found=false;
            for(int x=100;x<4000&&!found;x+=80)for(int yy=100;yy<4000&&!found;yy+=80){u.eo=x;u.ep=yy;if(u.cJ())found=true;}
            if(!found)return map("caseId",name+"_physical_modes","error","no water coordinate found");
        }
        for(String id:Arrays.asList("151","152","151")){
            Object action=null;for(Object candidate:u.N())if(id.equals(call(candidate,"O")))action=candidate;
            if(action==null)throw new IllegalStateException("missing "+id);
            String field=name.equals("attackSubmarine")?"a":"r";
            java.lang.reflect.Field request=u.getClass().getDeclaredField(field);request.setAccessible(true);
            Map<String,Object> row=map("action",id,"availableBefore",call(action,"a",new Class<?>[]{am.class,boolean.class},u,false),"before",unit(u),"requestBefore",request.get(u));
            boolean available=(Boolean)call(action,"a",new Class<?>[]{am.class,boolean.class},u,false);
            if(available)am.class.getMethod("a",S,boolean.class).invoke(u,action,false);
            row.put("handlerInvoked",available);
            if(!available)row.put("note","Already requested mode: unavailable action not invoked; updates finish existing request");
            row.put("immediately",unit(u));row.put("requestImmediately",request.get(u));row.put("underwaterImmediately",u.Q());
            int steps=0;boolean dive=id.equals("152");
            while(steps<2000&&(u.Q()!=dive||steps<200)){
                if(name.equals("attackSubmarine"))u.getClass().getMethod("s",float.class).invoke(u,1f);else u.a(1f);
                steps++;
            }
            row.put("steps",steps);row.put("after",unit(u));row.put("requestAfter",request.get(u));row.put("underwaterAfter",u.Q());row.put("overWater",u.cJ());
            y orderable=(y)u;row.put("physicalCapabilityGetters",map("l",u.l(),"ae",orderable.ae(),"af",orderable.af(),"ag",orderable.ag(),"ah",orderable.ah(),"m",orderable.m(),"z",orderable.z(),"aS",orderable.aS()));
            List<Object> afterActions=new ArrayList<>();for(Object a:u.N())afterActions.add(action(a,u));row.put("menuAfterPhysicalUpdates",afterActions);
            stages.add(row);
        }
        return map("caseId",name+"_physical_modes","source",name,"scope","native action handler plus original height updater; no match","stages",stages);
    }
    static Object predicates(as type,Integer tech){
        am u=fixture(type,tech);Map<String,Object> row=map("type",type.i(),"requestedTech",tech,"tech",u instanceof y?((y)u).V():null,"implementation",u.getClass().getName(),"orderable",u instanceof y);
        Map<String,Object> values=new LinkedHashMap<>();
        for(String method:Arrays.asList("bI","cW","bT","l","I","Y","Z","aa","ac","ad","ae","af","ag","ah","ai","aj","ak","al","an","aR","aS","aV","aY","aZ","z","y","m","bw","bB","cr")){
            try{values.put(method,u.getClass().getMethod(method).invoke(u));}catch(NoSuchMethodException absent){}catch(Throwable ex){values.put(method,map("error",ex.toString()));}
        }
        row.put("rawGetters",values);
        List<Object> targetPredicates=new ArrayList<>();
        if(u instanceof y){
            for(String targetName:Arrays.asList("c_tank","landFactory","crystalResource")){
                as targetType=ar.a(targetName);if(targetType==null)continue;
                am target=fixture(targetType,null);target.cu*=0.5f;
                for(boolean enemy:Arrays.asList(false,true)){
                    com.corrodinggames.rts.game.n targetTeam=enemy?new com.corrodinggames.rts.game.e(1,false):team;targetTeam.r=enemy?1:0;target.b(targetTeam);
                    targetPredicates.add(map("targetType",targetName,"enemy",enemy,"damaged",true,"repair_a",((y)u).a(target),"reclaim_l",((y)u).l(target),"attack_h",((y)u).h(target)));
                }
                target.ci();
            }
        }
        row.put("targetPredicates",targetPredicates);
        List<Object> carriers=new ArrayList<>();
        for(String name:Arrays.asList("hovercraft","dropship","experimentalDropship","experimentalGunship","experimentalGunshipLanded","nautilusSubmarine","nautilusSubmarineLand","nautilusSubmarineSurface","bugPickup")){
            am carrier=fixture(ar.a(name),null);carriers.add(map("carrier",name,"allowed",carrier.d(u,false)));carrier.ci();
        }
        row.put("emptyCarrierEligibility",carriers);row.put("transportSlotCost_cw",u.cw());
        return row;
    }
    static Object interaction(String source,String targetName,String kind,boolean enemy)throws Exception{
        y actor=(y)fixture(ar.a(source),null);am target=fixture(ar.a(targetName),null);
        actor.eo=900;actor.ep=900;target.eo=920;target.ep=900;
        if(enemy){com.corrodinggames.rts.game.n other=new com.corrodinggames.rts.game.e(1,false);other.r=1;target.b(other);}
        target.cu*=0.5f;double credits=team.o;
        Map<String,Object> row=map("caseId",source+"_"+kind+"_"+targetName+"_"+(enemy?"enemy":"own"),"source",source,"kind",kind,"targetBefore",unit(target),"actorBefore",unit(actor),"creditsBefore",credits,"repairPredicate",actor.a(target),"reclaimPredicate",actor.l(target));
        e command=packet(Arrays.asList(actor));if(kind.equals("repair"))command.b(target);else command.d(target);command.k();
        row.put("afterPacket",unit(actor));
        int steps=0;while(actor.av()>0&&steps<4000){actor.a(1f);steps++;}
        row.put("steps",steps);row.put("actorAfter",unit(actor));row.put("targetAfter",unit(target));row.put("creditsAfter",team.o);
        row.put("scope","original packet and single actor native updates; no match");return row;
    }
    static int queued(am u)throws Exception{return ((List<?>)Class.forName("com.corrodinggames.rts.game.units.d.l").getMethod("dx").invoke(u)).size();}
    static Object findAction(am u,String id)throws Exception{for(Object a:u.N())if(id.equals(call(a,"O")))return a;throw new IllegalStateException("Missing "+id);}
    static Object blink()throws Exception{
        y actor=(y)fixture(ar.a("experimentalGunship"),null);actor.eo=900;actor.ep=900;team.o=10000;
        Object unlock=findAction(actor,"_19"),blink=findAction(actor,"_20");
        Map<String,Object> row=map("caseId","experimentalGunship_unlock_and_blink","source","experimentalGunship","before",unit(actor),"blinkVisibleBefore",call(blink,"b",new Class<?>[]{am.class},actor));
        am.class.getMethod("a",S,boolean.class).invoke(actor,unlock,false);
        row.put("queueAfterUnlockSubmission",queued(actor));row.put("creditsAfterUnlockSubmission",team.o);
        int steps=0;while(queued(actor)>0&&steps<20000){actor.a(1f);steps++;}
        row.put("unlockSteps",steps);row.put("afterUnlock",unit(actor));row.put("blinkVisibleAfter",call(blink,"b",new Class<?>[]{am.class},actor));
        row.put("blinkAfterUnlock",action(blink,actor));
        e command=packet(Arrays.asList(actor));Object aid=call(blink,"N");
        e.class.getMethod("a",aid.getClass(),android.graphics.PointF.class,am.class).invoke(command,aid,new android.graphics.PointF(1300,900),null);command.k();
        row.put("afterBlinkSubmission",unit(actor));row.put("queueAfterBlinkSubmission",queued(actor));
        steps=0;while(queued(actor)>0&&steps<2000){actor.a(1f);steps++;}
        row.put("blinkSteps",steps);row.put("afterBlink",unit(actor));row.put("queueAfterBlink",queued(actor));row.put("blinkAvailableImmediatelyAfter",call(blink,"a",new Class<?>[]{am.class,boolean.class},actor,false));
        List<Object> projectiles=new ArrayList<>();
        for(Object raw:com.corrodinggames.rts.gameFramework.w.er.toArray())if(raw instanceof com.corrodinggames.rts.game.f){
            com.corrodinggames.rts.game.f projectile=(com.corrodinggames.rts.game.f)raw;
            if(projectile.j==actor){projectiles.add(map("id",projectile.eh,"x",projectile.eo,"y",projectile.ep));projectile.a(1f);}
        }
        row.put("ownedProjectilesUpdated",projectiles);row.put("afterProjectileUpdate",unit(actor));
        row.put("blinkAfterProjectile",action(blink,actor));
        row.put("scope","native unlock queue plus native targetGround packet and individual updates; no match");return row;
    }
    static Set<am> live(){Set<am> values=Collections.newSetFromMap(new IdentityHashMap<>());for(am u:am.bE.a())if(u!=null)values.add(u);return values;}
    static Object build()throws Exception{
        y actor=(y)fixture(ar.a("builder"),null);as type=ar.a("c_turret_t1");team.o=100000;
        List<Object> failed=new ArrayList<>();
        for(int x=200;x<=2000;x+=120)for(int yy=200;yy<=2000;yy+=120){
            actor.eo=x-40;actor.ep=yy;Set<am> before=live();double credits=team.o;
            e command=packet(Arrays.asList(actor));command.a(x,yy,type,1);command.k();Object afterPacket=unit(actor);
            am blueprint=null;int steps=0;
            while(steps<50&&blueprint==null){actor.a(1f);steps++;for(am u:live())if(!before.contains(u)&&u.r()==type&&!u.bV)blueprint=u;}
            if(blueprint==null){if(failed.size()<3)failed.add(map("x",x,"y",yy,"creditsBefore",credits,"creditsAfter",team.o,"actor",unit(actor)));continue;}
            Map<String,Object> row=map("caseId","builder_build_blueprint_to_complete","source","builder","target","c_turret_t1","requestedPoint",Arrays.asList(x,yy),"afterPacket",afterPacket,"stepsUntilBlueprint",steps,"blueprintFirstObserved",unit(blueprint),"creditsBefore",credits,"creditsAfterBlueprint",team.o,"failedCandidateCountAtLeast",failed.size(),"failedCandidateSamples",failed);
            int construction=0;while(blueprint.cm<1&&!blueprint.bV&&construction<20000){actor.a(1f);construction++;}
            row.put("constructionUpdates",construction);row.put("afterConstruction",unit(blueprint));row.put("actorAfter",unit(actor));row.put("creditsAfterConstruction",team.o);row.put("scope","original build packet and single builder updates, native placement in menu map; no match");return row;
        }
        return map("caseId","builder_build_blueprint_to_complete","unresolved","No successful native placement in bounded coordinate scan","failedCandidateSamples",failed);
    }
    public static void main(String[] args){try{
        S=Class.forName("com.corrodinggames.rts.game.units.a.s");
        android.os.Looper.a();l.aU=true;l.bb=true;l.aB=true;l.aJ=true;l.ck=new android.graphics.Point(1280,720);
        Class.forName("com.corrodinggames.rts.gameFramework.a.e").getField("c").set(null,Class.forName("com.corrodinggames.rts.gameFramework.a.f").getConstructor().newInstance());
        Class.forName("com.corrodinggames.rts.gameFramework.am").getField("a").set(null,Class.forName("com.corrodinggames.rts.gameFramework.av").getConstructor().newInstance());
        engine=l.a(new ServerContext(),null);l.aW=true;team=new com.corrodinggames.rts.game.e(0,false);team.r=0;team.o=RICH;engine.bs=team;
        List<Object> cases=new ArrayList<>();
        try{cases.add(batch());}catch(Throwable ex){cases.add(map("caseId","native_batch_append_replace_stop","error",ex.toString()));}
        for(String name:Arrays.asList("attackSubmarine","amphibiousJet"))try{cases.add(modes(name));}catch(Throwable ex){cases.add(map("caseId",name+"_physical_modes","error",ex.toString()));}
        Object[][] interactions={{"builder","landFactory","repair",false},{"builder","c_tank","repair",false},{"combatEngineer","c_tank","repair",false},{"combatEngineer","c_tank","repair",true},{"combatEngineer","c_tank","reclaim",false}};
        for(Object[] spec:interactions)try{cases.add(interaction((String)spec[0],(String)spec[1],(String)spec[2],(Boolean)spec[3]));}catch(Throwable ex){cases.add(map("caseId",Arrays.toString(spec),"error",ex.toString()));}
        try{cases.add(blink());}catch(Throwable ex){cases.add(map("caseId","experimentalGunship_unlock_and_blink","error",ex.toString()));}
        try{cases.add(build());}catch(Throwable ex){cases.add(map("caseId","builder_build_blueprint_to_complete","error",ex.toString()));}
        List<Object> snapshots=new ArrayList<>();
        for(Object raw:ar.ae){as type=(as)raw;if(ar.a(type instanceof Enum?((Enum<?>)type).name():type.i())!=type)continue;snapshots.add(predicates(type,null));if(Arrays.asList("landFactory","airFactory","seaFactory","laserDefence","supplyDepot").contains(type.i()))snapshots.add(predicates(type,2));}
        Files.writeString(Paths.get(args[0]),json(map("scope","original PC1.15 isolated fixtures, no full match","version",engine.u(),"cases",cases,"predicateStates",snapshots))+"\n",StandardCharsets.UTF_8);
        System.out.println("A03_NATIVE_OK cases="+cases.size()+" predicates="+snapshots.size());System.exit(0);
    }catch(Throwable ex){ex.printStackTrace();System.exit(1);}}
}

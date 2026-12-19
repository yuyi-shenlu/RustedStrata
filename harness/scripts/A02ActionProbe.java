import android.content.ServerContext;
import com.corrodinggames.rts.game.n;
import com.corrodinggames.rts.game.units.am;
import com.corrodinggames.rts.game.units.ar;
import com.corrodinggames.rts.game.units.as;
import com.corrodinggames.rts.game.units.y;
import com.corrodinggames.rts.gameFramework.l;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Original action predicates on isolated fixture units, not a match acceptance. */
public class A02ActionProbe {
    static Class<?> S;
    static n team;
    static final double RICH=1000000000;
    static Map<String,Object> map(Object... kv){
        Map<String,Object> result=new LinkedHashMap<>();
        for(int i=0;i<kv.length;i+=2)result.put((String)kv[i],kv[i+1]);
        return result;
    }
    static String json(Object value){
        if(value==null)return "null";
        if(value instanceof Number||value instanceof Boolean)return value.toString();
        if(value instanceof Map){List<String> rows=new ArrayList<>();for(Object k:((Map<?,?>)value).keySet())rows.add(json(k)+":"+json(((Map<?,?>)value).get(k)));return "{"+String.join(",",rows)+"}";}
        if(value instanceof Collection){List<String> rows=new ArrayList<>();for(Object v:(Collection<?>)value)rows.add(json(v));return "["+String.join(",",rows)+"]";}
        return "\""+value.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n").replace("\r","\\r").replace("\t","\\t")+"\"";
    }
    static Object call(Object action,String method,Class<?>[] types,Object... args)throws Exception{return S.getMethod(method,types).invoke(action,args);}
    static Object call(Object action,String method)throws Exception{return call(action,method,new Class<?>[0]);}
    static String typeId(Object value){return value instanceof as?((as)value).i():null;}
    static Object price(Object action,String method)throws Exception{
        Object value=call(action,method);
        if(value==null)return null;
        Map<String,Object> result=new LinkedHashMap<>();
        for(String name:Arrays.asList("b","c","d","e","f","g","h","i","j"))result.put(name,value.getClass().getField(name).get(value));
        result.put("credits",value.getClass().getMethod("a").invoke(value));
        result.put("nativeText",value.getClass().getMethod("a",boolean.class,boolean.class,int.class,boolean.class).invoke(value,true,true,20,false));
        return result;
    }
    static am fixture(as type,Integer requestedTech){
        am unit=type.a();unit.b(team);unit.cm=1;unit.eo=1000;unit.ep=1000;
        if(requestedTech!=null&&unit instanceof y)((y)unit).a(requestedTech);
        return unit;
    }
    static Map<String,Object> action(Object action,am unit)throws Exception{
        Map<String,Object> row=map("id",call(action,"O"),"class",action.getClass().getName(),"name",call(action,"b"),
            "target_i",typeId(call(action,"i")),"target_y",typeId(call(action,"y")),"target_E",typeId(call(action,"E")),
            "targetTech_t",call(action,"t"),
            "displayType",((Enum<?>)call(action,"f")).name(),"actionType",((Enum<?>)call(action,"e")).name(),
            "price",price(action,"B"),"streamingPrice",price(action,"r_"),"cost_c",call(action,"c"));
        Class<?> queueAction=Class.forName("com.corrodinggames.rts.game.units.a.w");
        if(queueAction.isInstance(action))row.put("buildRate_K",queueAction.getMethod("K").invoke(action));
        Class<?>[] amType={am.class};
        team.o=RICH;
        row.put("visible_b",call(action,"b",amType,unit));
        row.put("locked_g",call(action,"g",amType,unit));
        row.put("lockedReason_j",call(action,"j",amType,unit));
        row.put("availableRich_a_false",call(action,"a",new Class<?>[]{am.class,boolean.class},unit,false));
        row.put("availableRich_a_true",call(action,"a",new Class<?>[]{am.class,boolean.class},unit,true));
        team.o=0;
        row.put("availableZero_a_false",call(action,"a",new Class<?>[]{am.class,boolean.class},unit,false));
        team.o=RICH;
        if(action.getClass().getName().equals("com.corrodinggames.rts.game.units.custom.a.g")){
            Object config=action.getClass().getField("a").get(action);
            Map<String,Object> fields=new LinkedHashMap<>();
            for(String field:Arrays.asList("a","b","c","k","aL"))fields.put(field,config.getClass().getField(field).get(config));
            row.put("customConfigIdentity",fields);
        }
        return row;
    }
    static Map<String,Object> snapshot(as type,Integer tech){
        Map<String,Object> row=map("type",type.i(),"requestedTech",tech);
        try{
            am unit=fixture(type,tech);
            row.put("reportedType",unit.r().i());row.put("tech",unit instanceof y?((y)unit).V():null);
            row.put("implementation",unit.getClass().getName());
            row.put("builtProgress",unit.cm);row.put("team",team.k);
            List<Object> actions=new ArrayList<>();
            for(Object action:unit.N()){
                try{actions.add(action(action,unit));}catch(Throwable e){actions.add(map("id",call(action,"O"),"error",e.toString()));}
            }
            row.put("actions",actions);
        }catch(Throwable e){row.put("error",e.toString());}
        return row;
    }
    public static void main(String[] args){
        try{
            S=Class.forName("com.corrodinggames.rts.game.units.a.s");
            android.os.Looper.a();
            l.aU=true;l.bb=true;l.aB=true;l.aJ=true;l.ck=new android.graphics.Point(1280,720);
            Class.forName("com.corrodinggames.rts.gameFramework.a.e").getField("c").set(null,Class.forName("com.corrodinggames.rts.gameFramework.a.f").getConstructor().newInstance());
            Class.forName("com.corrodinggames.rts.gameFramework.am").getField("a").set(null,Class.forName("com.corrodinggames.rts.gameFramework.av").getConstructor().newInstance());
            l engine=l.a(new ServerContext(),null);l.aW=true;
            team=new com.corrodinggames.rts.game.e(0,false);team.o=RICH;
            List<Object> states=new ArrayList<>();
            for(Object value:ar.ae){
                as type=(as)value;
                as resolved=ar.a(type instanceof Enum?((Enum<?>)type).name():type.i());
                if(resolved!=type)continue;
                states.add(snapshot(type,null));
                if(Arrays.asList("landFactory","airFactory","seaFactory","laserDefence","supplyDepot").contains(type.i()))states.add(snapshot(type,2));
            }
            Map<String,Object> result=map("mode","original_predicate_fixture_auto_menu_map_no_match_no_ticks","gameVersion",engine.u(),
                "fixture",map("complete",true,"creditsRich",RICH,"creditsZero",0,"position",Arrays.asList(1000,1000),"team",0,"note","a(u,false/true) are raw predicates, not terrain checks or completion proof"),
                "states",states);
            Files.writeString(Paths.get(args[0]),json(result)+"\n",StandardCharsets.UTF_8);
            System.out.println("A02_ACTION_PROBE_OK states="+states.size());System.exit(0);
        }catch(Throwable e){e.printStackTrace();System.exit(1);}
    }
}

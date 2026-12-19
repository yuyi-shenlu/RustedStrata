import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public final class B04EngineProbe {
    public static void main(String[] args){Map<String,Object> out=new LinkedHashMap<>();try{
        NativeFullEngineSession session=new NativeFullEngineSession("maps/skirmish/[p2]Small_Island (2p).tmx");
        out.put("before",session.state());session.advance(600);out.put("after",session.state());out.put("status","recorded");
    }catch(Throwable ex){out.put("status","error");out.put("error",ex.toString());java.io.StringWriter log=new java.io.StringWriter();ex.printStackTrace(new java.io.PrintWriter(log));out.put("stack",log.toString());ex.printStackTrace();}
    try{Files.writeString(Paths.get(args[0]),A02ActionProbe.json(out)+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);}catch(Exception ex){ex.printStackTrace();}System.exit(0);}
}

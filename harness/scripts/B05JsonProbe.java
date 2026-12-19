import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Transport parser diagnostics only; no game classes or engine execution. */
public final class B05JsonProbe {
    static int checks;static final List<Object> results=new ArrayList<>();
    static void check(String name,boolean condition){checks++;results.add(Map.of("name",name,"passed",condition));if(!condition)throw new AssertionError(name);}
    static void invalid(String name,Runnable operation){boolean rejected=false;try{operation.run();}catch(IllegalArgumentException expected){rejected="invalid_json".equals(expected.getMessage())&&expected.getCause()==null;}check(name,rejected);}
    public static void main(String[] args)throws Exception {
        Object value=NativeAgentJson.parse(" {\"z\":[true,false,null,0,-0.00,1.250e+2],\"a\":\"中文\\n\\uD83D\\uDE80\"} \r\n");
        check("round_trip",NativeAgentJson.stringify(value).equals(NativeAgentJson.stringify(NativeAgentJson.parse(NativeAgentJson.stringify(value)))));
        check("decimal_native_type",NativeAgentJson.parse("123.50") instanceof BigDecimal);
        check("canonical_order_and_numbers",NativeAgentJson.canonical(NativeAgentJson.parse("{\"b\":-0.0,\"a\":1.000}")).equals("{\"a\":1,\"b\":0}"));
        check("canonical_equivalence",NativeAgentJson.canonical(NativeAgentJson.parse("{\"b\":1e3,\"a\":1}")).equals(NativeAgentJson.canonical(NativeAgentJson.parse("{\"a\":1.00,\"b\":1000}"))));
        check("big_ids_exact",NativeAgentJson.stringify(NativeAgentJson.parse("{\"id\":\"9223372036854775807\",\"n\":9223372036854775807}")).equals("{\"id\":\"9223372036854775807\",\"n\":9223372036854775807}"));
        Map<String,Object> ordered=new LinkedHashMap<>();ordered.put("z",1);ordered.put("a",2);check("stringify_insertion_order",NativeAgentJson.stringify(ordered).equals("{\"z\":1,\"a\":2}"));
        for(String bad:List.of(""," ","null true","truefalse","+1","01","-01",".5","1.","1e","1e+-1","NaN","Infinity","-Infinity","[1,]","{\"a\":1,}","{\"a\":1,\"a\":2}","{\"a\":1,\"\\u0061\":2}","{a:1}","\"\\x00\"","\"\\uZZZZ\"","\"a\nb\"","\"\\uD800\"","\"\\uDC00\"","[]x","[1\u00a0]"))invalid("malformed_"+checks,()->NativeAgentJson.parse(bad));
        invalid("null_source",()->NativeAgentJson.parse(null));
        String depth16="[".repeat(16)+"0"+"]".repeat(16);check("depth16_accepted",NativeAgentJson.parse(depth16) instanceof List<?>);
        invalid("depth17_rejected",()->NativeAgentJson.parse("["+depth16+"]"));
        List<Object> cyclic=new ArrayList<>();cyclic.add(cyclic);invalid("cycle_rejected",()->NativeAgentJson.stringify(cyclic));
        String many="["+"0,".repeat(11998)+"0]";check("12000_nodes_accepted",((List<?>)NativeAgentJson.parse(many)).size()==11999);
        invalid("12001_nodes_rejected",()->NativeAgentJson.parse("["+"0,".repeat(11999)+"0]"));
        invalid("serializer_node_limit",()->NativeAgentJson.stringify(java.util.Collections.nCopies(12000,0)));
        String longString="a".repeat(65536);check("string_limit_accepted",NativeAgentJson.parse("\""+longString+"\"").equals(longString));
        invalid("string_limit_rejected",()->NativeAgentJson.parse("\""+longString+"a\""));
        invalid("serializer_string_limit",()->NativeAgentJson.stringify(longString+"a"));
        invalid("serializer_unpaired_surrogate",()->NativeAgentJson.stringify("\uD800"));
        invalid("serializer_native_object",()->NativeAgentJson.stringify(new Object()));
        invalid("serializer_array",()->NativeAgentJson.stringify(new int[]{1,2}));
        invalid("serializer_nonstring_key",()->NativeAgentJson.stringify(Map.of(1,"x")));
        invalid("serializer_nan",()->NativeAgentJson.stringify(Double.NaN));
        invalid("serializer_infinity",()->NativeAgentJson.canonical(Float.POSITIVE_INFINITY));
        check("ordinary_number_types",NativeAgentJson.canonical(List.of((byte)1,(short)2,3,4L,5f,6d,new BigInteger("7"),new BigDecimal("8.00"))).equals("[1,2,3,4,5,6,7,8]"));
        Map<String,Object> out=new LinkedHashMap<>();out.put("status","PASS");out.put("scope","transport JSON only; no game or IPC validation");out.put("checks",checks);out.put("results",results);
        String json=NativeAgentJson.stringify(out)+"\n";if(args.length>0)Files.writeString(Path.of(args[0]),json,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);System.out.print(json);
    }
}

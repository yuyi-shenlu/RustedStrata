import java.nio.file.*;
import java.net.Socket;
import java.util.*;
import java.util.concurrent.*;
import com.corrodinggames.rts.gameFramework.e;

/** Trusted local diagnostic journal. It never sends game commands or changes native packet bytes. */
public final class NativeNetworkAttribution {
 static final String NONCE=UUID.randomUUID().toString();
 static final Path DIR=System.getProperty("b08.sideband")==null?null:Paths.get(System.getProperty("b08.sideband"));
 static final String EPOCH=System.getProperty("b07.worldEpoch","");
 static final Map<Object,List<Map<String,Object>>> streams=Collections.synchronizedMap(new WeakHashMap<>()),wires=Collections.synchronizedMap(new WeakHashMap<>()),origins=Collections.synchronizedMap(new WeakHashMap<>());
 static final Map<Object,String> incoming=Collections.synchronizedMap(new WeakHashMap<>()),outgoing=Collections.synchronizedMap(new WeakHashMap<>());
 static final Map<Object,Long> receivedOrdinals=Collections.synchronizedMap(new WeakHashMap<>());
 static final Map<Object,long[]> counters=Collections.synchronizedMap(new WeakHashMap<>());
 static final Map<Object,long[]> receivePositions=Collections.synchronizedMap(new WeakHashMap<>());
 static final Map<String,Object> seenConnections=new HashMap<>();
 static final ThreadLocal<Context> context=new ThreadLocal<>();
 static final ConcurrentLinkedQueue<Map<String,Object>> journal=new ConcurrentLinkedQueue<>();
 static final int MAX_JOURNAL=16384;static final java.util.concurrent.atomic.AtomicInteger queued=new java.util.concurrent.atomic.AtomicInteger();
 static volatile String fault;static volatile boolean journalDisabled;static volatile boolean enabled=!Boolean.getBoolean("b08.disableAttribution");static long dropped,written;static java.io.BufferedWriter log;
 static NativeCommandLifecycleObserver observer;
 static final class Context {Object wire;int index;List<e> decoded=new ArrayList<>();Context(Object wire){this.wire=wire;}}
 static Map<String,Object> map(Object...v){return NativeCommandChannel.map(v);}
 static Object field(Object o,String n)throws Exception {return o.getClass().getField(n).get(o);}
 @SuppressWarnings("unchecked") static void record(String fact,Map<String,Object> data){if(journalDisabled)return;if(queued.incrementAndGet()>MAX_JOURNAL){queued.decrementAndGet();fault="diagnostic_journal_capacity";return;}data.put("fact",fact);data.put("thread",Thread.currentThread().getName());data.put("monotonicNanos",Long.toString(System.nanoTime()));journal.offer((Map<String,Object>)NativeCommandLifecycleObserver.frozenCopy(data));}
 static void guard(Throwable ex){fault=ex.toString();}
 static boolean owner(){return observer!=null&&Thread.currentThread()==observer.engineThread;}
 static void attach(NativeCommandLifecycleObserver o,Path path)throws Exception {observer=o;log=Files.newBufferedWriter(path,StandardOpenOption.CREATE_NEW);if(System.getProperty("b08.agent.failure")!=null)fault="network_hooks_incomplete";}
 static void sinkFailure(Exception ex){fault="diagnostic_sink_unavailable:"+ex.getClass().getSimpleName();journalDisabled=true;observer.coverageFault(fault);}
 @SuppressWarnings("unchecked") static void drain()throws Exception {if(!owner())throw new IllegalStateException("engine thread required");Map<String,Object> row;while((row=journal.poll())!=null){queued.decrementAndGet();if(!journalDisabled)try{if(written>=Long.getLong("b08.journalFailAfter",Long.MAX_VALUE))throw new java.io.IOException("injected_diagnostic_sink_failure");log.write(A02ActionProbe.json(row));log.newLine();written++;}catch(java.io.IOException ex){sinkFailure(ex);}
   if(row.get("commands") instanceof List)for(var origin:(List<Map<String,Object>>)row.get("commands"))if(NONCE.equals(origin.get("sourceProcess"))){
    var r=observer.requests.get(origin.get("request"));if(r!=null&&r.networkEvidence!=null&&!"confirmed".equals(r.networkEvidence.get("level"))){
     if("sideband_span_missing".equals(row.get("fact"))){r.networkEvidence.put("level","unknown");r.networkEvidence.put("reason","diagnostic_span_missing");}
     else if("native_tcp_send_boundary".equals(row.get("fact")))r.networkEvidence.put("sendBoundaryObserved",true);
    }
   }
  }if(!journalDisabled)try{log.flush();}catch(java.io.IOException ex){sinkFailure(ex);}}
 static void finish()throws Exception {drain();context.remove();try{log.close();}catch(java.io.IOException ex){sinkFailure(ex);}}
 static String key(Object connection,boolean tx,long byteStart)throws Exception {
  Socket s=(Socket)field(connection,"d");if(s.getClass()!=Socket.class)throw new IllegalStateException("unsupported_transport");
  String a=s.getLocalAddress().getHostAddress().replace(':','_')+"_"+s.getLocalPort(),b=s.getInetAddress().getHostAddress().replace(':','_')+"_"+s.getPort();
  long[] count; synchronized(counters){String tuple=a.compareTo(b)<0?a+"__"+b:b+"__"+a;Object old=seenConnections.putIfAbsent(tuple,connection);if(old!=null&&old!=connection)throw new IllegalStateException("connection_generation_changed");count=counters.computeIfAbsent(connection,k->new long[2]);}
  long serial; synchronized(count){serial=++count[tx?0:1];}
  if(!tx){var pos=receivePositions.get(connection);if(pos==null||serial!=pos[1])throw new IllegalStateException("receive_callback_discontinuity");}
  return (tx?a+"__"+b:b+"__"+a)+"__byte"+byteStart;
 }
 static String digest(Object wire)throws Exception {return B04NativeObserverAgent.sha((byte[])field(wire,"c"));}
 static List<Map<String,Object>> cloneRows(List<Map<String,Object>> rows){List<Map<String,Object>> out=new ArrayList<>();for(var r:rows)out.add(new LinkedHashMap<>(r));return out;}
 public static void serializing(Object packet,Object stream){if(DIR==null||!enabled)return;try{
  if(!owner())return;
  List<Map<String,Object>> list=streams.computeIfAbsent(stream,k->new ArrayList<>());List<Map<String,Object>> source=origins.get(packet);
  if(source==null){var r=observer.packetRequests.get((e)packet);if(r!=null){Map<String,Object> row=map("epoch",EPOCH,"sourceProcess",NONCE,"request",r.requestId,"issuer",((e)packet).i==null?null:((e)packet).i.k,"localPacket",observer.packetId((e)packet));source=List.of(row);}}
  if(source==null||source.size()!=1)list.add(map("unregistered",true));else list.add(new LinkedHashMap<>(source.get(0)));
 }catch(Throwable ex){guard(ex);}}
 public static void wrapped(Object wire,Object stream){if(DIR==null||!enabled)return;try{var rows=streams.remove(stream);if(rows!=null)wires.put(wire,cloneRows(rows));}catch(Throwable ex){guard(ex);}}
 public static void sending(Object connection,Object wire,Object nativeStream){if(DIR==null||!enabled)return;try{
  long byteStart=((java.io.DataOutputStream)nativeStream).size();if(byteStart==Integer.MAX_VALUE)throw new IllegalStateException("native_stream_counter_saturated");String id=key(connection,true,byteStart);outgoing.put(connection,id);int type=(Integer)field(wire,"b");if((type!=10&&type!=20)||(type==10&&((byte[])field(wire,"c")).length<=8))return;
  List<Map<String,Object>> rows=wires.getOrDefault(wire,List.of());boolean drop=false;
  for(var row:rows)if(String.valueOf(row.get("request")).endsWith(System.getProperty("b08.dropRequest","\u0000")))drop=true;
  Map<String,Object> proof=map("worldEpoch",EPOCH,"wireOccurrence",id,"streamByteStart",byteStart,"streamOrdinal",counters.get(connection)[0],"messageType",type,"payloadSHA256",digest(wire),"commands",cloneRows(rows),"sourceProcess",NONCE);
  if(!drop&&fault==null){Path temp=DIR.resolve(id+".tmp-"+NONCE);Files.writeString(temp,A02ActionProbe.json(proof),StandardOpenOption.CREATE_NEW);Files.move(temp,DIR.resolve(id+".json"),StandardCopyOption.ATOMIC_MOVE);}
  else {dropped++;record("sideband_span_missing",map("wire",id,"type",type,"injected",drop,"commands",cloneRows(rows)));}
  record("native_tcp_send_boundary",proof);
 }catch(Throwable ex){guard(ex);}}
 public static void sent(Object connection,Object wire){if(DIR==null||!enabled)return;try{int type=(Integer)field(wire,"b");if((type==10&&((byte[])field(wire,"c")).length>8)||type==20)record("native_tcp_flush_returned",map("wireOccurrence",outgoing.get(connection),"messageType",type));}catch(Throwable ex){guard(ex);}}
 public static void header(Object connection,int length){if(DIR==null||!enabled)return;try{synchronized(receivePositions){long[] pos=receivePositions.computeIfAbsent(connection,k->new long[3]);pos[2]=pos[0];pos[0]+=8L+length;pos[1]++;}}catch(Throwable ex){guard(ex);}}
 public static void received(Object wire,Object connection){if(DIR==null||!enabled)return;try{long[] pos=receivePositions.get(connection);if(pos!=null&&pos[1]==Long.getLong("b08.omitReceiveAt",-1L)){record("receive_callback_omitted_for_test",map("streamOrdinal",pos[1]));return;}String id=key(connection,false,Objects.requireNonNull(pos)[2]);int type=(Integer)field(wire,"b");if((type==10&&((byte[])field(wire,"c")).length>8)||type==20){incoming.put(wire,id);receivedOrdinals.put(wire,pos[1]);record("native_tcp_complete_receive",map("wireOccurrence",id,"streamByteStart",pos[2],"streamOrdinal",pos[1],"messageType",type,"payloadSHA256",digest(wire)));}}catch(Throwable ex){guard(ex);}}
 public static void handling(Object wire){context.remove();if(DIR==null||!enabled)return;try{int type=(Integer)field(wire,"b");if(type==10||type==20)context.set(new Context(wire));}catch(Throwable ex){guard(ex);}}
 public static void handled(){if(DIR==null||!enabled)return;try{Context c=context.get();if(c!=null&&owner())for(e packet:c.decoded)if((Integer)field(c.wire,"b")==20&&!origins.getOrDefault(packet,List.of()).isEmpty()){
    var rows=origins.get(packet);if(!Boolean.TRUE.equals(rows.get(0).get("hostScheduled")))record("native_host_handler_without_schedule",map("origin",rows.get(0),"nativePacket",observer.packetId(packet)));
   }
 }catch(Throwable ex){guard(ex);}finally{context.remove();}}
 @SuppressWarnings("unchecked") public static void decoded(Object packet,Object reader){if(DIR==null||!enabled)return;try{
  if(!owner())return;Context c=context.get();if(c==null)return;int index=c.index++;c.decoded.add((e)packet);String id=incoming.get(c.wire);
  if(id==null||fault!=null){record("network_link_unresolved",map("reason",fault==null?"receive_boundary_missing":fault,"decodeIndex",index));return;}
  Path path=DIR.resolve(id+".json");if(!Files.exists(path)){record("network_link_unresolved",map("reason","sideband_missing_at_decode","wire",id,"decodeIndex",index));return;}
  var proof=NativeAgentProtocol.object(NativeAgentJson.parse(Files.readString(path)));
  if(!EPOCH.equals(proof.get("worldEpoch"))||!id.equals(proof.get("wireOccurrence"))||((Number)proof.get("streamOrdinal")).longValue()!=receivedOrdinals.get(c.wire)||((Number)proof.get("messageType")).intValue()!=(Integer)field(c.wire,"b")||!Objects.equals(proof.get("payloadSHA256"),digest(c.wire)))throw new IllegalStateException("transport_occurrence_mismatch");
  List<Map<String,Object>> rows=(List<Map<String,Object>>)proof.get("commands");if(index>=rows.size()||Boolean.TRUE.equals(rows.get(index).get("unregistered"))){record("network_link_unresolved",map("reason","unregistered_native_source","wire",id,"decodeIndex",index));return;}
  Map<String,Object> row=new LinkedHashMap<>(rows.get(index));int type=(Integer)field(c.wire,"b");
  row.put(type==20?"hostReceivedWire":"clientReceivedWire",id);row.put(type==20?"hostDecodeIndex":"clientDecodeIndex",index);
  origins.put(packet,List.of(row));record("native_packet_decoded",map("wire",id,"decodeIndex",index,"nativePacket",observer.packetId((e)packet),"origin",row));
  if(type==10&&Boolean.TRUE.equals(row.get("hostScheduled"))&&NONCE.equals(row.get("sourceProcess"))&&EPOCH.equals(row.get("epoch"))){
   var r=observer.requests.get((String)row.get("request"));e decoded=(e)packet;
   if(r==null||r.dispatched||observer.packetRequests.containsKey(decoded)||decoded.i==null||decoded.i.k!=observer.engine.bs.k||((Number)row.get("issuer")).intValue()!=decoded.i.k)throw new IllegalStateException("request_scope_or_duplicate_mapping");
   observer.packetRequests.put(decoded,r);r.networkEvidence=map("level","confirmed","mechanism","native_tcp_occurrence_chain","sent",true,"hostScheduled",true,"broadcastReceived",true,"localDecoded",true);
   observer.emit("network_request_reassociated",null,r.requestId,map("originalPacketId",r.packetId,"decodedPacketId",observer.packetId(decoded),"proof",row),"trusted_native_tcp_occurrences");
  }
 }catch(Throwable ex){guard(ex);}}
 public static void scheduled(Object packet){if(DIR==null||!enabled)return;try{if(!owner())return;var rows=origins.get(packet);if(rows!=null){if(observer.engine.bX.C){rows.get(0).put("hostScheduled",true);rows.get(0).put("scheduledFrame",((e)packet).c);}record(observer.engine.bX.C?"native_host_schedule_returned":"native_join_schedule_returned",map("origin",new LinkedHashMap<>(rows.get(0)),"nativePacket",observer.packetId((e)packet)));}}catch(Throwable ex){guard(ex);}}
 static Map<String,Object> stats(){return map("enabled",enabled,"fault",fault,"agentFailure",System.getProperty("b08.agent.failure"),"journalDisabled",journalDisabled,"writtenJournalEvents",written,"droppedSpans",dropped,"queuedJournal",queued.get(),"streamReferences",streams.size(),"wireReferences",wires.size(),"originReferences",origins.size(),"connectionReferences",counters.size());}
}

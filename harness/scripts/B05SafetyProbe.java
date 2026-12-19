import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/** Diagnostic fault and boundary tests; not an external-client scenario. */
public final class B05SafetyProbe {
    static void require(boolean condition,String name){if(!condition)throw new AssertionError(name);}
    public static void main(String[]args)throws Exception {
        Thread.currentThread().setName("B05-safety-engine");NativeFullEngineSession session=new NativeFullEngineSession("maps/skirmish/[p2]Small_Island (2p).tmx");
        NativeAgentDispatcher dispatcher=new NativeAgentDispatcher(session,Paths.get(args[1]),2);
        String input="{\"worldEpoch\":\""+dispatcher.epoch+"\",\"requestId\":\"fault-after-submit\",\"subjects\":[\"4\"],\"kind\":\"move\",\"point\":{\"x\":1200,\"y\":1600}}";
        Map<String,Object> body=NativeAgentProtocol.normalize("command",NativeAgentJson.parse(input));Object[] result=new Object[1];boolean[] guards=new boolean[2];
        Thread network=new Thread(()->{result[0]=dispatcher.admit(0,"command",body,System.nanoTime());try{dispatcher.projection.observe(dispatcher.players.get(0),dispatcher.epoch);}catch(IllegalStateException expected){guards[0]=true;}catch(Exception failure){throw new RuntimeException(failure);}try{dispatcher.beforeFrame();}catch(IllegalStateException expected){guards[1]=true;}catch(Exception failure){throw new RuntimeException(failure);}},"B05-safety-network");network.start();network.join();
        require(guards[0]&&guards[1],"all_native_entry_points_reject_other_thread");require(session.engine.cf.b.isEmpty(),"network_only_enqueued_before_boundary");
        dispatcher.beforeFrame();NativeAgentDispatcher.Entry entry=dispatcher.entries.get("0:fault-after-submit");
        require(entry.engineSubmitted,"actual_packet_submitted");Map<String,Object> minimum=NativeAgentProtocol.object(NativeAgentJson.parse(entry.safeJson.get()));require(Boolean.TRUE.equals(minimum.get("engineSubmitted")),"submission_visible_before_projection_fault");
        NativeCommandLifecycleObserver.Record record=dispatcher.observer.requests.get(entry.internalId);String originalStage=record.stage;
        // 只破坏诊断归档，不改游戏。
        record.stage=NativeObserverHistory.ARCHIVED;String fallback=dispatcher.safeRefresh(entry);record.stage=originalStage;
        Map<String,Object> safe=NativeAgentProtocol.object(NativeAgentJson.parse(fallback));require(Boolean.TRUE.equals(safe.get("engineSubmitted"))&&safe.get("result").equals("unknown")&&safe.get("limitation").equals("projection_unavailable"),"projection_fault_keeps_native_submission_fact");
        NativeAgentDispatcher.Reply retry=(NativeAgentDispatcher.Reply)dispatcher.admit(0,"command",body,System.nanoTime());require(retry.json().contains("\"idempotentReplay\":true"),"fault_retry_does_not_submit_again");require(session.engine.cf.b.size()==1,"exactly_one_original_packet");
        session.step();dispatcher.afterFrame();session.step();dispatcher.afterFrame();
        Map<String,Object> pending=NativeAgentProtocol.normalize("command",NativeAgentJson.parse(input.replace("fault-after-submit","pending-on-close")));
        Object waiting=dispatcher.admit(0,"command",pending,System.nanoTime());int nativeBefore=session.engine.cf.b.size();dispatcher.close();
        NativeAgentDispatcher.Reply rejected=((CompletableFuture<NativeAgentDispatcher.Reply>)waiting).get();require(rejected.status()==503&&rejected.json().contains("world_closed_before_submission"),"queued_request_closed_without_native_submission");require(session.engine.cf.b.size()==nativeBefore,"close_never_submits_pending_input");
        Object closed=dispatcher.admit(0,"command",NativeAgentProtocol.normalize("command",NativeAgentJson.parse(input.replace("fault-after-submit","after-closed"))),System.nanoTime());require(closed instanceof NativeAgentDispatcher.Reply&&((NativeAgentDispatcher.Reply)closed).status()==503,"closed_world_rejects_admission");
        String json=NativeAgentJson.stringify(NativeAgentProtocol.map("status","PASS","scope","diagnostic failure and owner-thread helper; not external HTTP or full scenario acceptance","guards",List.of(guards[0],guards[1]),"projectionFaultReceipt",safe,"pendingClosedReceipt",NativeAgentJson.parse(rejected.json()),"packetsCreated",dispatcher.observer.packetSerial,"frame",session.engine.bx,"stats",dispatcher.stats()));
        Files.writeString(Paths.get(args[0]),json+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);System.out.println("B05 safety helper PASS");System.exit(0);
    }
}

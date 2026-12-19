import com.corrodinggames.rts.game.i;
import com.corrodinggames.rts.game.n;
import com.corrodinggames.rts.game.units.*;
import java.io.*;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.locks.LockSupport;

/** Native replay reader and original outer loop; no external command submission. */
public final class B07ReplayProbe {
    static Map<String,Object> map(Object...v){return NativeCommandChannel.map(v);}
    static NativeFullEngineSession session;
    static Object field(Object owner,String name)throws Exception {
        Field f=owner.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(owner);
    }
    static String sha(Path p)throws Exception {
        MessageDigest md=MessageDigest.getInstance("SHA-256");
        try(InputStream in=Files.newInputStream(p)){byte[] b=new byte[65536];for(int n;(n=in.read(b))>=0;)md.update(b,0,n);}
        return HexFormat.of().formatHex(md.digest());
    }
    static Map<String,Object> replayState()throws Exception {
        var e=session.engine;var r=e.cb;
        return map("active",r.i(),"playing",r.j(),"recording",r.k(),"endedGate",field(r,"s"),
            "commandsRead",field(r,"y"),"commandsIssued",field(r,"z"),"checksumMismatchCount",field(r,"l"),
            "checksumErrorFlag",field(r,"k"),"ignoreReplay",r.n,"frameMultiplier",r.v,
            "saveVersion",r.q,"gameVersion",r.r,"frame",e.bx,"gameTimeMs",e.by,"speed",e.bt,"H",e.H,
            "networkStepRate",e.bX.c(),"networked",e.bX.B,"seed",e.bJ,"setupSeed",e.bX.ay.q,
            "victory",e.dq,"defeat",e.dt,"outerCalls",session.outerCalls);
    }
    static Map<String,Object> witness(){
        var e=session.engine;List<Object> units=new ArrayList<>();List<am> sorted=new ArrayList<>();
        for(am u:am.bE.a())if(u!=null&&!u.ej)sorted.add(u);sorted.sort(Comparator.comparingLong(u->u.eh));
        for(am u:sorted){List<Object> q=new ArrayList<>();if(u instanceof y)q.addAll(NativeCommandLifecycleObserver.queue((y)u));
            units.add(map("id",Long.toString(u.eh),"type",u.r().i(),"player",u.bX.k,"x",u.eo,"y",u.ep,
                "hp",u.cu,"built",u.cm,"dead",u.bV,"tasks",q));}
        List<Object> credits=new ArrayList<>(),loss=new ArrayList<>();
        for(int p=0;p<2;p++){n team=n.k(p);credits.add(team==null?null:team.o);loss.add(team==null?null:team.F);}
        return map("frame",e.bx,"by",e.by,"units",units,"credits",credits,"eligibleLoss",loss);
    }
    static final class LogEvidence {
        long lines,normalEnd,unexpectedEnd,checksumMatches,checksumMismatchMessages,extraChecksumMismatchMessages,skippedCommands,frameWarnings,resyncLoads,truncatedLines;
        final List<String> anomalyExamples=new ArrayList<>();
        synchronized void line(String s,boolean truncated){
            lines++;if(truncated)truncatedLines++;
            if(s.contains("end of replay block found"))normalEnd++;
            if(s.contains("Replay ended (unexpected)")||s.contains("IOException, read of replay?"))unexpectedEnd++;
            if(s.contains("checksums are matching frameNumber:"))checksumMatches++;
            if(s.contains("checksums don't match!!"))checksumMismatchMessages++;
            if(s.contains("extraChecksum:")&&s.contains("(failed)"))extraChecksumMismatchMessages++;
            if(s.contains("incorrect frameNumber, skipping command:"))skippedCommands++;
            if((s.contains("replay:updateGameFrame")||s.contains("replay.updateGameFrame:")||s.contains("replay:resync"))&&s.contains("expected:"))frameWarnings++;
            if(s.contains("Loading resync from replay"))resyncLoads++;
            if(anomalyExamples.size()<32&&(s.contains("don't match")||s.contains("(failed)")||s.contains("unexpected")||s.contains("skipping command")||s.contains("expected:")))anomalyExamples.add(s);
        }
        synchronized Map<String,Object> state(){return map("lines",lines,"normalEndMarkers",normalEnd,"unexpectedEndMessages",unexpectedEnd,
            "checksumMatches",checksumMatches,"checksumMismatchMessages",checksumMismatchMessages,"extraChecksumMismatchMessages",extraChecksumMismatchMessages,
            "skippedCommands",skippedCommands,"frameWarnings",frameWarnings,"resyncLoads",resyncLoads,"truncatedLines",truncatedLines,"anomalyExamples",new ArrayList<>(anomalyExamples));}
    }
    static final class LogTap extends OutputStream {
        final PrintStream original;final LogEvidence evidence;final ByteArrayOutputStream line=new ByteArrayOutputStream();boolean truncated;
        LogTap(PrintStream original,LogEvidence evidence){this.original=original;this.evidence=evidence;}
        @Override public synchronized void write(int v){original.write(v);observe(v);}
        @Override public synchronized void write(byte[] b,int off,int len){original.write(b,off,len);for(int j=off;j<off+len;j++)observe(b[j]&255);}
        void observe(int v){if(v==10){evidence.line(line.toString(StandardCharsets.UTF_8),truncated);line.reset();truncated=false;}else if(v!=13){if(line.size()<4096)line.write(v);else truncated=true;}}
        @Override public void flush(){original.flush();}
    }
    public static void main(String[]args){
        Map<String,Object> out=map("schema","B07-native-replay-v1","manualCommandReplay",false,"guiVerified",false);
        PrintStream originalOut=System.out,originalErr=System.err;LogEvidence logs=new LogEvidence();int exit=1;Path output=null,input=null;BufferedWriter sampleWriter=null;
        try{
            if(args.length!=3)throw new IllegalArgumentException("replayPath outputPath limitFrames");
            input=Paths.get(args[0]).toAbsolutePath().normalize();output=Paths.get(args[1]).toAbsolutePath().normalize();
            if(!Files.isRegularFile(input)||Files.exists(output)||input.equals(output))throw new IllegalArgumentException("existing input and new distinct output required");
            Path samplePath=Paths.get(output.toString()+".samples.jsonl");sampleWriter=Files.newBufferedWriter(samplePath,StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);out.put("samplesPath",samplePath.toString());
            int limit=Integer.parseInt(args[2]);if(limit<1||limit>2000000)throw new IllegalArgumentException("limitFrames out of range");
            Set<Integer> witnessFrames=new TreeSet<>();String requested=System.getProperty("b07.replayWitnessFrames","");
            if(!requested.isEmpty())for(String frame:requested.split(",")){witnessFrames.add(Integer.parseInt(frame));if(witnessFrames.size()>256)throw new IllegalArgumentException("too many witness frames");}
            int realSeconds=Integer.getInteger("b07.replayRealtimeSeconds",5);if(realSeconds<3||realSeconds>10)throw new IllegalArgumentException("realtime clip must be 3..10 seconds");
            out.put("input",map("path",input.toString(),"bytes",Files.size(input),"SHA256Before",sha(input)));
            out.put("conditions",map("limitFrames",limit,"realtimeClipSecondsRequested",realSeconds,"extraWitnessFrames",new ArrayList<>(witnessFrames),"java",System.getProperty("java.version"),"entry","gameFramework.ba.a(String,File) -> game.i.a(float,int)","freshBootstrap",true));
            System.setOut(new PrintStream(new LogTap(originalOut,logs),true,StandardCharsets.UTF_8));System.setErr(new PrintStream(new LogTap(originalErr,logs),true,StandardCharsets.UTF_8));
            Thread.currentThread().setName("B07-native-replay");session=new NativeFullEngineSession(null,null,false);i e=session.engine;
            if(e.cb.n||e.cb.h||e.aw)throw new IllegalStateException("default replay/debug predicates changed");
            boolean loaded=e.cb.a(input.getFileName().toString(),input.toFile());out.put("loadAccepted",loaded);
            if(!loaded||!e.cb.j())throw new IllegalStateException("native_replay_load_rejected");
            int speedActions=0;while(e.bt!=1f&&speedActions<8){e.cb.b();speedActions++;}
            if(e.bt!=1f||e.cb.v!=1||e.cb.n)throw new IllegalStateException("native_replay_1x_not_established");
            out.put("nativeSpeedActions",speedActions);out.put("initial",replayState());out.put("initialWitness",witness());
            List<Object> sampleFrames=new ArrayList<>();int last=-1,startFrame=e.bx;long began=System.nanoTime(),next=began,clipEnd=began+realSeconds*1000000000L;
            long clipCalls=0,clipWall=0;int clipStartFrame=e.bx,clipFinalFrame=e.bx,clipStartMs=e.by,clipFinalMs=e.by;String reason="FRAME_BOUND_REACHED";
            long wallLimit=Long.getLong("b07.replayWallSeconds",180L)*1000000000L;boolean clipRecorded=false;
            while(e.bx-startFrame<limit){
                if((Boolean)field(e.cb,"s")){reason="NATIVE_ENDED_GATE";break;}
                if(e.bt!=1f||e.cb.v!=1)throw new IllegalStateException("playback multiplier changed before native end");
                long now=System.nanoTime();if(now-began>wallLimit){reason="WALL_BOUND_REACHED";break;}
                session.step();
                if(e.bx!=last&&(e.bx%300==0||witnessFrames.contains(e.bx))){last=e.bx;sampleFrames.add(e.bx);sampleWriter.write(A02ActionProbe.json(map("state",replayState(),"witness",witness(),"wallNanos",System.nanoTime()-began)));sampleWriter.newLine();}
                if(now<clipEnd){
                    clipCalls++;clipFinalFrame=e.bx;clipFinalMs=e.by;next+=16666667L;long delay=next-System.nanoTime();if(delay>0)LockSupport.parkNanos(delay);
                    clipWall=System.nanoTime()-began;
                }else if(!clipRecorded){clipRecorded=true;out.put("afterRealtimeClip",replayState());}
            }
            out.put("endReason",reason);out.put("final",replayState());out.put("finalWitness",witness());out.put("sampleFrames",sampleFrames);
            out.put("realtimeClip",map("wallNanos",clipWall,"outerCalls",clipCalls,"startFrame",clipStartFrame,"endFrame",clipFinalFrame,"startMs",clipStartMs,"endMs",clipFinalMs,"requestedOuterHz",60,"wallClockPaced",true));
            out.put("playbackWallNanos",System.nanoTime()-began);out.put("trace",NativeEngineTrace.state());
            boolean normal=(Boolean)field(e.cb,"s")&&logs.normalEnd>0&&logs.unexpectedEnd==0;
            boolean consistent=normal&&((Integer)field(e.cb,"l"))==0&&logs.skippedCommands==0&&logs.frameWarnings==0&&Objects.equals(field(e.cb,"y"),field(e.cb,"z"));
            out.put("normalNativeEndConfirmed",normal);out.put("verdict",consistent?"PASS":normal?"FAIL":"UNRESOLVED");exit=consistent?0:normal?5:4;
        }catch(Throwable ex){ex.printStackTrace();out.put("error",ex.toString());out.put("verdict","FAIL");try{if(session!=null){out.put("final",replayState());out.put("trace",NativeEngineTrace.state());}}catch(Throwable ignored){}exit=1;
        }finally{
            out.put("nativeLogEvidence",logs.state());
            try{if(sampleWriter!=null)sampleWriter.close();if(session!=null){session.engine.cb.e();out.put("closed",!session.engine.cb.i());}if(input!=null&&Files.isRegularFile(input))out.put("inputSHA256After",sha(input));}catch(Throwable ex){out.put("closeError",ex.toString());exit=1;}
            System.setOut(originalOut);System.setErr(originalErr);
            try{if(output!=null)Files.writeString(output,A02ActionProbe.json(out)+"\n",StandardCharsets.UTF_8,StandardOpenOption.CREATE_NEW);}catch(Throwable ex){ex.printStackTrace();exit=2;}
        }
        System.exit(exit);
    }
}

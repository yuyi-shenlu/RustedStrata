import java.lang.instrument.*;
import java.security.ProtectionDomain;
import java.nio.file.*;
import java.util.*;
import jdk.internal.org.objectweb.asm.*;
import jdk.internal.org.objectweb.asm.commons.AdviceAdapter;

/** Observe native TCP boundaries; every original instruction and exception path is retained. */
public final class B08NetworkObserverAgent {
 static final String J="com/corrodinggames/rts/gameFramework/j/", E="com/corrodinggames/rts/gameFramework/e";
 static final Map<String,String> EXPECTED=new HashMap<>();
 public static void premain(String args,Instrumentation inst)throws Exception {
  B04NativeObserverAgent.premain(args,inst);
  // Pin the additional classes against the frozen JAR, never against a replacement implementation.
  Properties pins=new Properties();try(var in=Files.newInputStream(Paths.get(System.getProperty("b08.classPins")))){pins.load(in);}
  for(String n:List.of("ad","as","e","d"))EXPECTED.put(J+n,pins.getProperty(n));
  inst.addTransformer(new ClassFileTransformer(){public byte[] transform(ClassLoader loader,String name,Class<?> type,ProtectionDomain pd,byte[] bytes){
   if(!EXPECTED.containsKey(name))return null;
   try{
    if(!Objects.equals(EXPECTED.get(name),B04NativeObserverAgent.sha(bytes)))throw new IllegalStateException("frozen network class mismatch: "+name);
    var hierarchy=new B04NativeObserverAgent.Hierarchy(loader);var reader=new ClassReader(bytes);
    var writer=new ClassWriter(reader,ClassWriter.COMPUTE_FRAMES|ClassWriter.COMPUTE_MAXS){protected String getCommonSuperClass(String a,String b){return hierarchy.common(a,b);}};
    List<String> sites=new ArrayList<>();
    reader.accept(new ClassVisitor(Opcodes.ASM8,writer){public MethodVisitor visitMethod(int access,String method,String desc,String sig,String[] exceptions){
     var delegate=super.visitMethod(access,method,desc,sig,exceptions);
     boolean handler=name.equals(J+"ad")&&method.equals("a")&&desc.equals("(L"+J+"au;)V");
     boolean schedule=name.equals(J+"ad")&&method.equals("a")&&desc.equals("(L"+E+";)V");
     boolean wrap=name.equals(J+"as")&&method.equals("a")&&desc.equals("(II)L"+J+"au;");
     boolean send=name.equals(J+"e")&&method.equals("run")&&desc.equals("()V");
     boolean receive=name.equals(J+"d")&&method.equals("a")&&desc.equals("()V");
     boolean nativeUpdate=name.equals(J+"ad")&&method.equals("a")&&desc.equals("(F)V");
     if(!(handler||schedule||wrap||send||receive||nativeUpdate))return delegate;
     sites.add(method+desc);
     return new AdviceAdapter(Opcodes.ASM8,delegate,access,method,desc){int ints,flushes,readInts;boolean received;final Label begin=new Label(),end=new Label(),cleanup=new Label();
      void call(String n,String d){super.visitMethodInsn(INVOKESTATIC,"NativeNetworkAttribution",n,d,false);}
      protected void onMethodEnter(){if(handler){loadArg(0);call("handling","(Ljava/lang/Object;)V");visitLabel(begin);}}
      protected void onMethodExit(int opcode){if(opcode==ATHROW){if(handler)call("handled","()V");return;}
       if(handler)call("handled","()V");
       if(schedule){loadArg(0);call("scheduled","(Ljava/lang/Object;)V");}
       if(wrap&&opcode==ARETURN){dup();loadThis();call("wrapped","(Ljava/lang/Object;Ljava/lang/Object;)V");}
      }
      public void visitFieldInsn(int op,String owner,String field,String d){
       if(receive&&!received&&op==GETFIELD&&owner.equals(J+"au")&&field.equals("b")){
        received=true;dup();loadThis();super.visitFieldInsn(GETFIELD,J+"d","b","L"+J+"c;");call("received","(Ljava/lang/Object;Ljava/lang/Object;)V");
       }
       super.visitFieldInsn(op,owner,field,d);
      }
      public void visitMethodInsn(int op,String owner,String called,String d,boolean itf){
       if(send&&owner.equals("java/io/DataOutputStream")&&called.equals("writeInt")&&++ints==3){
        dup2();int size=newLocal(Type.INT_TYPE),stream=newLocal(Type.getType(Object.class));storeLocal(size);storeLocal(stream);
        loadThis();super.visitFieldInsn(GETFIELD,J+"e","f","L"+J+"c;");visitVarInsn(ALOAD,1);loadLocal(stream);call("sending","(Ljava/lang/Object;Ljava/lang/Object;Ljava/lang/Object;)V");
       }
       if((handler||nativeUpdate)&&owner.equals(E)&&called.equals("a")&&d.equals("(L"+J+"as;)V")){
        dup2();call("serializing","(Ljava/lang/Object;Ljava/lang/Object;)V");
       }
       if(handler&&owner.equals(E)&&called.equals("a")&&d.equals("(L"+J+"k;)V")){
        int stream=newLocal(Type.getType(Object.class));int packet=newLocal(Type.getType(Object.class));
        dup2();storeLocal(stream);storeLocal(packet);super.visitMethodInsn(op,owner,called,d,itf);loadLocal(packet);loadLocal(stream);call("decoded","(Ljava/lang/Object;Ljava/lang/Object;)V");return;
       }
       super.visitMethodInsn(op,owner,called,d,itf);
       if(receive&&owner.equals("java/io/DataInputStream")&&called.equals("readInt")&&++readInts==1){
        dup();loadThis();super.visitFieldInsn(GETFIELD,J+"d","b","L"+J+"c;");swap();call("header","(Ljava/lang/Object;I)V");
       }
       if(send&&owner.equals("java/io/DataOutputStream")&&called.equals("flush")&&++flushes==2){
        loadThis();super.visitFieldInsn(GETFIELD,J+"e","f","L"+J+"c;");visitVarInsn(ALOAD,1);call("sent","(Ljava/lang/Object;Ljava/lang/Object;)V");
       }
      }
      public void visitMaxs(int stack,int locals){
       if(send&&(ints!=4||flushes!=2))throw new IllegalStateException("native send sites changed");
       if(receive&&(!received||readInts!=2))throw new IllegalStateException("native receive sites changed");
       if(handler){visitLabel(end);visitTryCatchBlock(begin,end,cleanup,null);visitLabel(cleanup);call("handled","()V");super.visitInsn(ATHROW);}
       super.visitMaxs(stack,locals);
      }
     };
    }},ClassReader.EXPAND_FRAMES);
    if(sites.size()!=(name.equals(J+"ad")?3:1))throw new IllegalStateException("native network method coverage changed");
    byte[] changed=writer.toByteArray();Files.writeString(Paths.get(System.getProperty("b02.agent.audit")),A02ActionProbe.json(NativeCommandChannel.map("networkClass",name,"originalSHA256",B04NativeObserverAgent.sha(bytes),"transformedSHA256",B04NativeObserverAgent.sha(changed),"sites",sites))+"\n",StandardOpenOption.CREATE,StandardOpenOption.APPEND);return changed;
   }catch(Throwable ex){System.setProperty("b08.agent.failure",ex.toString());ex.printStackTrace();return null;}
  }});
 }
}

package dev.lumen;

import com.google.gson.Gson;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.block.BlockState;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Direction;
import net.minecraft.util.math.Vec3d;
import net.minecraft.text.Text;
import org.lwjgl.glfw.GLFW;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

public final class MinecraftExporter implements ClientModInitializer {
    private static final int R=12, H=8, SIDE=2*R+1, HEIGHT=2*H+1, TOTAL=SIDE*SIDE*HEIGHT;
    private static final double[] X={1,0,0},Y={0,1,0},Z={0,0,1};
    private final Gson gson=new Gson();
    private final HttpClient http=HttpClient.newBuilder().connectTimeout(Duration.ofMillis(750)).build();
    private final AtomicBoolean busy=new AtomicBoolean();
    private final AtomicLong ack=new AtomicLong(-1);
    private boolean active,held;
    private ClientWorld previous;
    private long generation=0;
    private int tick,index;
    private BlockPos origin;
    private ArrayList<Part> building=new ArrayList<>();
    private List<Part> complete=List.of();

    record Camera(double[] p,double[] r,double[] u,double[] f,double fov) {}
    record Part(double[] p,double[] r,double[] u,double[] b,double[] s,double[] c,
                double metal,double rough,double emit,double ior,double specular,
                double[] emissionColor) {}
    record Environment(double clock,double sunSize,double brightness,boolean celestial) {}
    record Update(Camera camera,double[] sun,List<Part> parts,Environment environment,
                  List<Part> avatar,List<Part> character,List<Part> lights) {}

    @Override public void onInitializeClient() { ClientTickEvents.END_CLIENT_TICK.register(this::tick); }

    private void reset() {
        origin=null; index=0; building.clear(); complete=List.of(); generation++;
    }
    private void tick(MinecraftClient mc) {
        boolean down=GLFW.glfwGetKey(mc.getWindow().getHandle(),GLFW.GLFW_KEY_F8)==GLFW.GLFW_PRESS;
        boolean edge=down&&!held; held=down;
        boolean local=mc.world!=null&&mc.player!=null&&mc.isInSingleplayer()
            &&mc.getServer()!=null&&!mc.getServer().isRemote();
        if (!local||mc.world!=previous) {
            active=false; previous=mc.world; reset();
            return;
        }
        if(edge&&mc.currentScreen==null) {
            active=!active; reset();
            mc.player.sendMessage(Text.literal("Lumen export "+(active?"enabled":"disabled")),true);
        }
        if(!active) return;
        tick++;
        // Read world only on the client thread, bounded work per tick.
        if(origin==null) { origin=mc.player.getBlockPos(); index=0; building=new ArrayList<>(); }
        for(int budget=0;budget<1000&&index<TOTAL;budget++,index++) {
            int dx=index%SIDE-R, dz=(index/SIDE)%SIDE-R, dy=index/(SIDE*SIDE)-H;
            BlockPos p=origin.add(dx,dy,dz);
            if(!mc.world.isInBuildLimit(p)||!mc.world.getChunkManager().isChunkLoaded(p.getX()>>4,p.getZ()>>4)) continue;
            BlockState state=mc.world.getBlockState(p);
            if(state.isAir()||!state.isOpaqueFullCube(mc.world,p)) continue;
            boolean exposed=false;
            for(Direction d:Direction.values()) {
                BlockPos n=p.offset(d);
                if(!mc.world.getChunkManager().isChunkLoaded(n.getX()>>4,n.getZ()>>4)) continue;
                if(!mc.world.getBlockState(n).isOpaqueFullCube(mc.world,n)) { exposed=true; break; }
            }
            if(!exposed) continue;
            int color=state.getMapColor(mc.world,p).color;
            double[] rgb={(color>>16&255)/255.0,(color>>8&255)/255.0,(color&255)/255.0};
            building.add(new Part(new double[]{p.getX()+.5,p.getY()+.5,p.getZ()+.5},
                X,Y,Z,new double[]{1,1,1},rgb,0,.8,state.getLuminance()/15.0*4,1.5,.4,rgb));
        }
        if(index==TOTAL) { complete=List.copyOf(building); generation++; origin=null; }
        if(tick%2!=0||!busy.compareAndSet(false,true)) return;
        var cam=mc.gameRenderer.getCamera();
        Vec3d pos=cam.getPos();
        double yaw=Math.toRadians(cam.getYaw()),pitch=Math.toRadians(cam.getPitch());
        double sy=Math.sin(yaw),cy=Math.cos(yaw),sp=Math.sin(pitch),cp=Math.cos(pitch);
        Camera camera=new Camera(new double[]{pos.x,pos.y,pos.z},
            new double[]{-cy,0,-sy},new double[]{-sy*sp,cp,cy*sp},
            new double[]{-sy*cp,-sp,cy*cp},mc.options.getFov().getValue());
        double phase=(Math.floorMod(mc.world.getTimeOfDay(),24000L)/24000.0)*2*Math.PI;
        double[] sun={Math.cos(phase),Math.sin(phase),0};
        long rev=generation;
        boolean geometry=ack.get()!=rev;
        Update update=new Update(camera,sun,geometry?complete:null,
            new Environment((Math.floorMod(mc.world.getTimeOfDay()+6000,24000L))/1000.0,11,2,true),
            geometry?List.of():null,geometry?List.of():null,geometry?List.of():null);
        // Serialize and perform I/O away from the game thread; at most one in flight.
        java.util.concurrent.CompletableFuture.supplyAsync(()->gson.toJson(update))
            .thenCompose(body->http.sendAsync(HttpRequest.newBuilder(URI.create("http://127.0.0.1:8765/api/update"))
                .timeout(Duration.ofSeconds(2)).header("Content-Type","application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build(),HttpResponse.BodyHandlers.discarding()))
            .whenComplete((response,error)->{
                if(error==null&&response.statusCode()==204&&geometry) ack.set(rev);
                busy.set(false);
            });
    }
}

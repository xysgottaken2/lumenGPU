// Lite 0.2: independent radiance reconstruction from an estimated single-view surface.
Texture2D<float4> image : register(t0);
Texture2D<float4> history : register(t1);
Texture2D<float4> previousGuide : register(t2);
SamplerState linearClamp : register(s0);
cbuffer Params : register(b0) {
    float2 pixel; float2 sourcePixel;
    uint frame; uint rays; uint steps; uint flags;
    float strength; float temporal; float2 sunAngles;
};
struct VSOut { float4 pos:SV_Position; float2 uv:TEXCOORD0; };
VSOut vs(uint id:SV_VertexID) {
    VSOut o; o.uv=float2((id<<1)&2,id&2);
    o.pos=float4(o.uv*float2(2,-2)+float2(-1,1),0,1); return o;
}
float lum(float3 c) { return dot(c,float3(.2126,.7152,.0722)); }
float3 linearize(float3 c) { return pow(saturate(c),2.2); }
float3 encode(float3 c) { return pow(saturate(c),1.0/2.2); }
float hash(float2 p) { return frac(sin(dot(p,float2(127.1,311.7)))*43758.5453); }
float4 clean(VSOut i):SV_Target {
    float3 center=linearize(image.SampleLevel(linearClamp,i.uv,0).rgb);
    float3 sum=center; float weight=1;
    // Mild bilateral prefilter; preserves edges and does not claim to remove baked lighting.
    if(flags&1) {
        const float2 offsets[4]={float2(1,0),float2(-1,0),float2(0,1),float2(0,-1)};
        [unroll] for(uint k=0;k<4;k++) {
            float3 c=linearize(image.SampleLevel(linearClamp,i.uv+offsets[k]*sourcePixel,0).rgb);
            float w=.28*exp(-abs(lum(c)-lum(center))*18);
            sum+=c*w; weight+=w;
        }
    }
    float3 c=sum/weight;
    // Luminance is NOT depth. This proxy only gives a stable surface-relief heuristic.
    float z=saturate(.55-.32*sqrt(lum(c))+.12*(1-i.uv.y));
    if(flags&128) return float4(c,z);
    // Estimate broad illumination, preserving chroma and limiting the correction.
    float broad=0;
    const float2 dirs[4]={float2(1,0),float2(-1,0),float2(0,1),float2(0,-1)};
    [unroll] for(uint k=0;k<4;k++) {
        broad+=lum(linearize(image.SampleLevel(linearClamp,i.uv+dirs[k]*pixel*8,0).rgb));
    }
    broad*=.25;
    float gain=clamp(pow((.12+broad)/(.12+lum(c)),.42),.70,1.45);
    float3 albedo=saturate(c*gain*1.2);
    // Smoothed luminance + screen position is only a relative depth proxy.
    z=clamp(.60-.27*sqrt(saturate(.65*broad+.35*lum(c)))+.16*(1-i.uv.y),.08,.95);
    return float4(albedo,z);
}
float4 legacyTrace(VSOut i) {
    float4 base=image.SampleLevel(linearClamp,i.uv,0);
    float dx=image.SampleLevel(linearClamp,i.uv+float2(pixel.x,0),0).a-image.SampleLevel(linearClamp,i.uv-float2(pixel.x,0),0).a;
    float dy=image.SampleLevel(linearClamp,i.uv+float2(0,pixel.y),0).a-image.SampleLevel(linearClamp,i.uv-float2(0,pixel.y),0).a;
    float2 grad=float2(dx,dy);
    float3 normal=normalize(float3(-grad*9,1));
    float3 indirect=0, specular=0; float hits=0, reflectionHits=0;
    float rotation=hash(i.pos.xy+float2(frame*17.13,frame*3.71))*6.2831853;
    [loop] for(uint r=0;r<rays;r++) {
        float angle=rotation+6.2831853*(float(r)+.5)/max(float(rays),1);
        float2 dir=float2(cos(angle),sin(angle));
        float2 stride=dir*pixel*2.5;
        [loop] for(uint j=1;j<=steps;j++) {
            float2 uv=i.uv+stride*float(j);
            if(any(uv<=0)||any(uv>=1)) break;
            float4 q=image.SampleLevel(linearClamp,uv,0);
            float expected=base.a+dot(grad,dir)*float(j)*.65;
            // A discontinuity in pseudo-depth is a possible screen-space hit.
            float delta=expected-q.a;
            if(delta>.012&&delta<.24) {
                float w=1.0/(1+.35*float(j));
                indirect+=q.rgb*w; hits+=w;
                float alignment=saturate(dot(dir,normalize(-grad+float2(.0001,0))));
                float sw=w*pow(alignment,4);
                specular+=q.rgb*sw; reflectionHits+=sw;
                break;
            }
        }
    }
    float coverage=saturate(hits/max(float(rays),1));
    float3 gi=indirect/max(hits,.001);
    float3 refl=specular/max(reflectionHits,.001);
    float3 result=base.rgb;
    if(flags&2) result+=strength*.35*coverage*gi*(.3+.7*base.rgb);
    if(flags&4) result*=1-strength*.38*coverage;
    // Reflections are artistic, not material-aware; limit contribution.
    if(flags&8) result+=strength*.16*saturate(reflectionHits/max(float(rays),1))*refl*(.25+.75*(1-normal.z));
    float currentLuma=lum(base.rgb);
    float4 old=history.SampleLevel(linearClamp,i.uv,0);
    // Same-pixel temporal accumulation; reject large changes, no motion vectors.
    float blend=(flags&16)?temporal*(1-smoothstep(.012,.07,abs(old.a-currentLuma))):0;
    result=lerp(result,clamp(old.rgb,result-.10,result+.10),blend);
    return float4(saturate(result),currentLuma);
}

static const float PI=3.14159265;
float random(inout uint seed) {
    seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
    return float(seed & 0x00ffffffu)/16777216.0;
}
float aspectRatio() { return pixel.y/pixel.x; }
float viewDepth(float proxy) { return .7+proxy*proxy*15; }
float3 pointAt(float2 uv,float proxy) {
    float z=viewDepth(proxy);
    return float3((uv.x*2-1)*aspectRatio()*.70*z,(1-uv.y*2)*.70*z,z);
}
float2 project(float3 p) {
    return float2(.5+p.x/(2*.70*aspectRatio()*p.z),.5-p.y/(2*.70*p.z));
}
float3 pointSample(float2 uv) { return pointAt(uv,image.SampleLevel(linearClamp,uv,0).a); }
float3 surfaceNormal(float2 uv,float3 p) {
    float2 x=float2(pixel.x,0),y=float2(0,pixel.y);
    float3 a=pointSample(uv+x)-p,b=p-pointSample(uv-x);
    float3 c=pointSample(uv+y)-p,d=p-pointSample(uv-y);
    float3 n=cross(dot(a,a)<dot(b,b)?a:b,dot(c,c)<dot(d,d)?c:d);
    float len=length(n);
    n=len>1e-6?n/len:float3(0,0,-1);
    return dot(n,p)>0?-n:n;
}
float3 sunDir() {
    return normalize(float3(cos(sunAngles.x)*cos(sunAngles.y),
        sin(sunAngles.y),sin(sunAngles.x)*cos(sunAngles.y)));
}
float3 sky(float3 direction) {
    float h=saturate(direction.y*.5+.5);
    return lerp(float3(.19,.16,.13),float3(.43,.57,.80),h)*strength;
}
bool march(float3 p,float3 direction,out float2 hitUV) {
    hitUV=0;
    float last=-1;
    [loop] for(uint j=0;j<steps;j++) {
        float t=.045+(float(j)+1)*(.045+.023*float(j));
        float3 q=p+direction*t;
        if(q.z<=.05) return false;
        float2 uv=project(q);
        if(any(uv<=pixel)||any(uv>=1-pixel))return false;
        float z=viewDepth(image.SampleLevel(linearClamp,uv,0).a);
        float delta=q.z-z;
        float thickness=.025+z*.025;
        if(last<0&&delta>=0&&delta<thickness) {hitUV=uv;return true;}
        last=delta;
    }
    return false;
}
float3 cosineDirection(float3 n,inout uint seed) {
    float a=random(seed)*2*PI,r=sqrt(random(seed));
    float3 t=normalize(cross(abs(n.y)<.95?float3(0,1,0):float3(1,0,0),n));
    float3 b=cross(n,t);
    return normalize(t*(r*cos(a))+b*(r*sin(a))+n*sqrt(max(0,1-r*r)));
}
float3 directLight(float3 p,float3 n,float3 albedo) {
    float3 l=sunDir();
    float cosine=saturate(dot(n,l));
    float2 uv;
    float visibility=1;
    if((flags&4)&&cosine>0&&march(p+n*.035,l,uv))visibility=0;
    return albedo*(float3(1.0,.88,.72)*1.25*strength*cosine*visibility);
}
float4 trace(VSOut i):SV_Target {
    if(flags&128)return legacyTrace(i);
    float4 guide=image.SampleLevel(linearClamp,i.uv,0);
    if(flags&512)return float4(0,0,0,guide.a);
    float3 p=pointAt(i.uv,guide.a);
    float3 n=surfaceNormal(i.uv,p);
    // The input image supplies reflectance estimates, NEVER initial radiance.
    float3 radiance=float3(0,0,0);
    radiance+=directLight(p,n,guide.rgb);
    uint seed=(uint(i.pos.x)*1973u+uint(i.pos.y)*9277u+frame*26699u+911u)|1u;
    float3 sampled=0;
    [loop] for(uint s=0;s<rays;s++) {
        float3 pos=p,normal=n,albedo=guide.rgb,throughput=1;
        float3 direction=cosineDirection(normal,seed);
        // Optional weak specular lobe; no material data exists.
        bool spec=(flags&8)&&random(seed)<.12;
        if(spec) direction=normalize(lerp(reflect(normalize(p),n),direction,.20));
        uint maxBounces=(flags&1024)?2u:1u;
        [loop] for(uint bounce=0;bounce<maxBounces;bounce++) {
            throughput*=spec?lerp(float3(.12,.12,.12),albedo,.3):albedo;
            float2 uv;
            if(!(flags&2)||!march(pos+normal*.035,direction,uv)) {
                sampled+=throughput*sky(direction);break;
            }
            float4 next=image.SampleLevel(linearClamp,uv,0);
            pos=pointAt(uv,next.a);normal=surfaceNormal(uv,pos);albedo=next.rgb;
            sampled+=throughput*directLight(pos,normal,albedo);
            spec=false;direction=cosineDirection(normal,seed);
        }
    }
    radiance+=sampled/max(float(rays),1);
    float4 prior=previousGuide.SampleLevel(linearClamp,i.uv,0);
    float3 old=history.SampleLevel(linearClamp,i.uv,0).rgb;
    float change=max(length(prior.rgb-guide.rgb)*2,abs(prior.a-guide.a)*10);
    float blend=(flags&16)?temporal*(1-smoothstep(.025,.18,change)):0;
    radiance=lerp(radiance,clamp(old,radiance-.25,radiance+.25),blend);
    return float4(max(0,radiance),guide.a);
}

float4 present(VSOut i):SV_Target {
    if(flags&32) return float4(history.SampleLevel(linearClamp,i.uv,0).rgb,1);
    if(flags&64) {float z=image.SampleLevel(linearClamp,i.uv,0).a;return float4(z,z,z,1);}
    float3 c=image.SampleLevel(linearClamp,i.uv,0).rgb;
    if(!(flags&128)&&!(flags&256)) c=c/(1+c*.55);
    return float4(encode(c),1);
}

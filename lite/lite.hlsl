// Image-only stochastic screen-space lighting. No true scene depth/materials.
Texture2D<float4> image : register(t0);
Texture2D<float4> history : register(t1);
SamplerState linearClamp : register(s0);
cbuffer Params : register(b0) {
    float2 pixel; float2 sourcePixel;
    uint frame; uint rays; uint steps; uint flags;
    float strength; float temporal; float2 padding;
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
    return float4(c,z);
}
float4 trace(VSOut i):SV_Target {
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
float4 present(VSOut i):SV_Target {
    if(flags&32) return float4(history.SampleLevel(linearClamp,i.uv,0).rgb,1);
    if(flags&64) {float z=image.SampleLevel(linearClamp,i.uv,0).a;return float4(z,z,z,1);}
    return float4(encode(image.SampleLevel(linearClamp,i.uv,0).rgb),1);
}

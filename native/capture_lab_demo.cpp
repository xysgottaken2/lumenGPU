// Own D3D11 sample: explicit draw-call observation, not an injector.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi.h>
#include <DirectXMath.h>
#include <wrl/client.h>
#include <chrono>
#include <algorithm>
#include <memory>
#include "capture_lab_win.hpp"
#include "primitives.hpp"
using Microsoft::WRL::ComPtr;
using namespace DirectX;
void ck(HRESULT hr,const char* why){if(FAILED(hr))throw std::runtime_error(why);}
LRESULT CALLBACK proc(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_DESTROY){PostQuitMessage(0);return 0;}return DefWindowProcW(h,m,w,l);}
struct Constants {XMFLOAT4X4 mvp;XMFLOAT4 color;};
static const char shader[]=R"(
cbuffer DrawConstants:register(b0){row_major float4x4 mvp;float4 tint;};
Texture2D<float4> colorMap:register(t0);SamplerState samp:register(s0);
struct Out{float4 p:SV_Position;float2 uv:TEXCOORD0;};
Out vs(float3 p:POSITION,float2 uv:TEXCOORD0){Out o;o.p=mul(float4(p,1),mvp);o.uv=uv;return o;}
float4 ps(Out i):SV_Target{return float4(tint.rgb*lerp(float3(1,1,1),colorMap.Sample(samp,i.uv).rgb,tint.a),1);}
)";
ComPtr<ID3DBlob> compile(const char* entry,const char* model){
 ComPtr<ID3DBlob> b,err;ck(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,entry,model,0,0,b.GetAddressOf(),err.GetAddressOf()),"shader compilation failed");return b;
}
std::vector<V> cube(){
 using namespace primitives;std::vector<V> v;V p[8]={{-.5f,-.5f,-.5f},{.5f,-.5f,-.5f},{.5f,.5f,-.5f},{-.5f,.5f,-.5f},{-.5f,-.5f,.5f},{.5f,-.5f,.5f},{.5f,.5f,.5f},{-.5f,.5f,.5f}};
 int faces[6][4]={{0,1,2,3},{4,5,6,7},{0,4,7,3},{1,5,6,2},{0,1,5,4},{3,2,6,7}};
 for(auto& f:faces)quad(v,p[f[0]],p[f[1]],p[f[2]],p[f[3]],{0,0,0});return v;
}
struct Geometry {ComPtr<ID3D11Buffer> vb,ib;lab::Mesh captured;};
ComPtr<ID3D11Buffer> buffer(ID3D11Device* dev,UINT bytes,UINT bind,const void* data){
 D3D11_BUFFER_DESC d{};d.ByteWidth=bytes;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=bind;D3D11_SUBRESOURCE_DATA init{};init.pSysMem=data;
 ComPtr<ID3D11Buffer> b;ck(dev->CreateBuffer(&d,&init,b.GetAddressOf()),"draw buffer");return b;
}
void observeBuffer(ID3D11Device* dev,ID3D11DeviceContext* ctx,ID3D11Buffer* src,void* dst,size_t bytes){
 D3D11_BUFFER_DESC d{};src->GetDesc(&d);if(bytes!=d.ByteWidth)throw std::runtime_error("buffer size");
 d.Usage=D3D11_USAGE_STAGING;d.BindFlags=0;d.MiscFlags=0;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
 ComPtr<ID3D11Buffer> stage;ck(dev->CreateBuffer(&d,nullptr,stage.GetAddressOf()),"staging buffer");ctx->CopyResource(stage.Get(),src);
 D3D11_MAPPED_SUBRESOURCE m{};ck(ctx->Map(stage.Get(),0,D3D11_MAP_READ,0,&m),"buffer readback");std::memcpy(dst,m.pData,bytes);ctx->Unmap(stage.Get(),0);
}
Geometry uploadAndObserve(ID3D11Device* dev,ID3D11DeviceContext* ctx,const std::vector<V>& v){
 std::vector<lab::Vertex> vertices;std::vector<uint16_t> indices;
 for(size_t i=0;i<v.size();i+=3){
  V n=triangleNormal(v[i],v[i+1],v[i+2]);float x=std::fabs(n.x),y=std::fabs(n.y),z=std::fabs(n.z);
  for(int k=0;k<3;++k){V p=v[i+k];lab::Vertex a{p,0,0};
   if(x>=y&&x>=z){a.u=p.z+.5f;a.v=.5f-p.y;}else if(y>=z){a.u=p.x+.5f;a.v=p.z+.5f;}else{a.u=p.x+.5f;a.v=.5f-p.y;}
   size_t j=0;for(;j<vertices.size();++j)if(std::memcmp(&vertices[j],&a,sizeof(a))==0)break;
   if(j==vertices.size())vertices.push_back(a);indices.push_back(uint16_t(j));
  }
 }
 if(vertices.size()>lab::maxVertices||indices.size()>lab::maxIndices)throw std::runtime_error("lab mesh budget");
 Geometry g;g.vb=buffer(dev,UINT(vertices.size()*sizeof(lab::Vertex)),D3D11_BIND_VERTEX_BUFFER,vertices.data());
 g.ib=buffer(dev,UINT(indices.size()*sizeof(uint16_t)),D3D11_BIND_INDEX_BUFFER,indices.data());
 g.captured.count=uint32_t(vertices.size());g.captured.indexCount=uint32_t(indices.size());
 observeBuffer(dev,ctx,g.vb.Get(),g.captured.vertices,vertices.size()*sizeof(lab::Vertex));
 observeBuffer(dev,ctx,g.ib.Get(),g.captured.indices,indices.size()*sizeof(uint16_t));return g;
}
ComPtr<ID3D11ShaderResourceView> createAndObserveTexture(ID3D11Device* dev,ID3D11DeviceContext* ctx,lab::Frame& frame,unsigned slot){
 // Original synthetic brick/checker pattern, not third-party content.
 std::vector<uint32_t> p(lab::texturePixels);for(unsigned y=0;y<lab::textureSide;++y)for(unsigned x=0;x<lab::textureSide;++x){
  unsigned bx=(x+((y/32)%2)*32)%64,by=y%32;
  unsigned c=slot==0?(bx<3||by<3?65:((x/16+y/16)%2?225:175)):(((x/16+y/16)%2)?215:100);p[y*lab::textureSide+x]=0xff000000u|c|(c<<8)|(c<<16);
 }
 D3D11_TEXTURE2D_DESC d{};d.Width=d.Height=UINT(lab::textureSide);d.MipLevels=d.ArraySize=1;d.Format=DXGI_FORMAT_R8G8B8A8_UNORM;d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_DEFAULT;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
 D3D11_SUBRESOURCE_DATA init{};init.pSysMem=p.data();init.SysMemPitch=UINT(lab::textureSide*4);
 ComPtr<ID3D11Texture2D> tex,staging;ck(dev->CreateTexture2D(&d,&init,tex.GetAddressOf()),"texture");
 ComPtr<ID3D11ShaderResourceView> srv;ck(dev->CreateShaderResourceView(tex.Get(),nullptr,srv.GetAddressOf()),"texture view");
 d.Usage=D3D11_USAGE_STAGING;d.BindFlags=0;d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;ck(dev->CreateTexture2D(&d,nullptr,staging.GetAddressOf()),"texture staging");
 ctx->CopyResource(staging.Get(),tex.Get());D3D11_MAPPED_SUBRESOURCE m{};ck(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&m),"texture readback");
 for(size_t y=0;y<lab::textureSide;++y)std::memcpy(frame.pixels[slot]+y*lab::textureSide,static_cast<const unsigned char*>(m.pData)+y*m.RowPitch,lab::textureSide*4);
 ctx->Unmap(staging.Get(),0);return srv;
}
int main(){try{
 constexpr UINT W=800,H=450;WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=L"LumenCaptureLabSource";wc.hCursor=LoadCursor(nullptr,IDC_ARROW);RegisterClassW(&wc);
 HWND hwnd=CreateWindowW(wc.lpszClassName,L"Lumen Universal 0.3 | DX11 source",WS_OVERLAPPEDWINDOW&~WS_THICKFRAME,CW_USEDEFAULT,CW_USEDEFAULT,820,490,nullptr,nullptr,wc.hInstance,nullptr);if(!hwnd)throw std::runtime_error("window");
 DXGI_SWAP_CHAIN_DESC sd{};sd.BufferDesc.Width=W;sd.BufferDesc.Height=H;sd.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;sd.SampleDesc.Count=1;sd.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sd.BufferCount=2;sd.OutputWindow=hwnd;sd.Windowed=TRUE;sd.SwapEffect=DXGI_SWAP_EFFECT_DISCARD;
 ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> ctx;ComPtr<IDXGISwapChain> swap;
 ck(D3D11CreateDeviceAndSwapChain(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&sd,swap.GetAddressOf(),dev.GetAddressOf(),nullptr,ctx.GetAddressOf()),"D3D11 device");
 ComPtr<ID3D11Texture2D> back,depth;ck(swap->GetBuffer(0,IID_PPV_ARGS(back.GetAddressOf())),"back buffer");
 ComPtr<ID3D11RenderTargetView> target;ck(dev->CreateRenderTargetView(back.Get(),nullptr,target.GetAddressOf()),"render target");
 D3D11_TEXTURE2D_DESC dd{};dd.Width=W;dd.Height=H;dd.MipLevels=dd.ArraySize=1;dd.Format=DXGI_FORMAT_D24_UNORM_S8_UINT;dd.SampleDesc.Count=1;dd.BindFlags=D3D11_BIND_DEPTH_STENCIL;ck(dev->CreateTexture2D(&dd,nullptr,depth.GetAddressOf()),"depth");
 ComPtr<ID3D11DepthStencilView> dsv;ck(dev->CreateDepthStencilView(depth.Get(),nullptr,dsv.GetAddressOf()),"depth view");
 auto vsb=compile("vs","vs_5_0"),psb=compile("ps","ps_5_0");ComPtr<ID3D11VertexShader> vs;ComPtr<ID3D11PixelShader> ps;
 ck(dev->CreateVertexShader(vsb->GetBufferPointer(),vsb->GetBufferSize(),nullptr,vs.GetAddressOf()),"vertex shader");ck(dev->CreatePixelShader(psb->GetBufferPointer(),psb->GetBufferSize(),nullptr,ps.GetAddressOf()),"pixel shader");
 D3D11_INPUT_ELEMENT_DESC elements[]={{"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0},{"TEXCOORD",0,DXGI_FORMAT_R32G32_FLOAT,0,12,D3D11_INPUT_PER_VERTEX_DATA,0}};ComPtr<ID3D11InputLayout> layout;ck(dev->CreateInputLayout(elements,2,vsb->GetBufferPointer(),vsb->GetBufferSize(),layout.GetAddressOf()),"input layout");
 D3D11_BUFFER_DESC cd{};cd.ByteWidth=sizeof(Constants);cd.Usage=D3D11_USAGE_DEFAULT;cd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;ComPtr<ID3D11Buffer> cb;ck(dev->CreateBuffer(&cd,nullptr,cb.GetAddressOf()),"constants");
 D3D11_RASTERIZER_DESC rd{};rd.FillMode=D3D11_FILL_SOLID;rd.CullMode=D3D11_CULL_NONE;rd.DepthClipEnable=TRUE;ComPtr<ID3D11RasterizerState> raster;ck(dev->CreateRasterizerState(&rd,raster.GetAddressOf()),"raster state");
 Geometry geom[2]={uploadAndObserve(dev.Get(),ctx.Get(),cube()),uploadAndObserve(dev.Get(),ctx.Get(),primitives::wedge(true))};
 lab::Channel channel;DWORD pid=GetCurrentProcessId();if(!channel.open(true,pid,L"Frame"))throw std::runtime_error("shared memory");lab::Remote remote;bool published=false;
 auto frameStorage=std::make_unique<lab::Frame>();auto& frame=*frameStorage;frame.sourcePid=pid;frame.api=lab::dx11;frame.meshes[0]=geom[0].captured;frame.meshes[1]=geom[1].captured;
 ComPtr<ID3D11ShaderResourceView> textures[2]={createAndObserveTexture(dev.Get(),ctx.Get(),frame,0),createAndObserveTexture(dev.Get(),ctx.Get(),frame,1)};
 D3D11_SAMPLER_DESC sd2{};sd2.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;sd2.AddressU=sd2.AddressV=sd2.AddressW=D3D11_TEXTURE_ADDRESS_WRAP;sd2.MaxAnisotropy=1;sd2.ComparisonFunc=D3D11_COMPARISON_NEVER;sd2.MaxLOD=D3D11_FLOAT32_MAX;
 ComPtr<ID3D11SamplerState> sampler;ck(dev->CreateSamplerState(&sd2,sampler.GetAddressOf()),"sampler");
 Scene world=demo();frame.p=world.p;frame.r=world.r;frame.u=world.u;frame.f=world.f;frame.sun=world.sun;frame.fov=world.fov;
 auto last=std::chrono::steady_clock::now();float t=0,yaw=0,pitch=-.188f;bool paused=false,paint=true,prevP=false,prevT=false;ShowWindow(hwnd,SW_SHOW);
 for(bool running=true;running;){
  MSG msg;while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){if(msg.message==WM_QUIT)running=false;TranslateMessage(&msg);DispatchMessageW(&msg);}if(!running)break;
  auto now=std::chrono::steady_clock::now();float dt=std::min(.05f,std::chrono::duration<float>(now-last).count());last=now;
  int dx=0,dy=0;uint32_t mask=lab::keys(hwnd)|remote.poll(pid,dx,dy);auto key=[&](uint32_t k){return (mask&k)!=0;};
  bool kp=key(lab::Pause),kt=key(lab::Texture);if(kp&&!prevP)paused=!paused;if(kt&&!prevT)paint=!paint;prevP=kp;prevT=kt;
  if(!paused)t+=dt;
  yaw+=float(int(key(lab::Right))-int(key(lab::Left)))*dt*1.5f+dx*.0025f;pitch=std::clamp(pitch+float(int(key(lab::Up))-int(key(lab::Down)))*dt*1.5f-dy*.0025f,-1.4f,1.4f);
  frame.f={std::sin(yaw)*std::cos(pitch),std::sin(pitch),-std::cos(yaw)*std::cos(pitch)};frame.r={std::cos(yaw),0,std::sin(yaw)};frame.u=primitives::unit(primitives::cross(frame.r,frame.f));
  frame.p=primitives::add(frame.p,primitives::mul(primitives::add(primitives::mul(frame.f,float(int(key(lab::W))-int(key(lab::S)))),primitives::mul(frame.r,float(int(key(lab::D))-int(key(lab::A))))),dt*4));
  Part& moving=world.parts[4];moving.r={std::cos(t),0,-std::sin(t)};moving.b={std::sin(t),0,std::cos(t)};
  world.parts[5].p.x=1.7f+.8f*std::sin(t*1.5f);
  auto* rt=target.Get();ctx->OMSetRenderTargets(1,&rt,dsv.Get());float clear[]={.06f,.09f,.14f,1};ctx->ClearRenderTargetView(rt,clear);ctx->ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH|D3D11_CLEAR_STENCIL,1,0);
  D3D11_VIEWPORT vp{0,0,float(W),float(H),0,1};ctx->RSSetViewports(1,&vp);ctx->RSSetState(raster.Get());ctx->IASetInputLayout(layout.Get());ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(vs.Get(),nullptr,0);ctx->PSSetShader(ps.Get(),nullptr,0);auto* cbuf=cb.Get();ctx->VSSetConstantBuffers(0,1,&cbuf);ctx->PSSetConstantBuffers(0,1,&cbuf);auto* samp=sampler.Get();ctx->PSSetSamplers(0,1,&samp);
  XMMATRIX view=XMMatrixLookToRH(XMVectorSet(frame.p.x,frame.p.y,frame.p.z,1),XMVectorSet(frame.f.x,frame.f.y,frame.f.z,0),XMVectorSet(frame.u.x,frame.u.y,frame.u.z,0));
  XMMATRIX proj=XMMatrixPerspectiveFovRH(XMConvertToRadians(frame.fov),float(W)/H,.05f,200.f);
  frame.partCount=0;
  for(size_t i=0;i<world.parts.size();++i){
   Part p=world.parts[i];unsigned mesh=i==5?1:0;p.shape=float(mesh+3);
   XMMATRIX model=XMMatrixSet(p.r.x*p.s.x,p.r.y*p.s.x,p.r.z*p.s.x,0,p.u.x*p.s.y,p.u.y*p.s.y,p.u.z*p.s.y,0,p.b.x*p.s.z,p.b.y*p.s.z,p.b.z*p.s.z,0,p.p.x,p.p.y,p.p.z,1);
   Constants c{};XMStoreFloat4x4(&c.mvp,model*view*proj);bool textured=paint&&(i==0||i==3||i==5);unsigned slot=i==0?1:0;auto* texView=textures[slot].Get();ctx->PSSetShaderResources(0,1,&texView);if(textured){p.tex[0]=float(slot+1);p.tex[2]=p.tex[3]=1;p.tex[6]=p.tex[7]=1;}c.color={p.c.x,p.c.y,p.c.z,textured?1.f:0.f};ctx->UpdateSubresource(cb.Get(),0,nullptr,&c,0,0);
   auto* vb=geom[mesh].vb.Get();UINT stride=sizeof(lab::Vertex),off=0;ctx->IASetVertexBuffers(0,1,&vb,&stride,&off);ctx->IASetIndexBuffer(geom[mesh].ib.Get(),DXGI_FORMAT_R16_UINT,0);ctx->DrawIndexed(geom[mesh].captured.indexCount,0,0);
   // Explicit metadata from this app's known draw constants; no attempt
   // to decode arbitrary unknown shaders or read game memory.
   frame.parts[frame.partCount++]=p;
  }
  ++frame.seq;frame.tick=GetTickCount64();if(channel.write(frame,published?lab::poseBytes:sizeof(frame)))published=true;ck(swap->Present(1,0),"present");
 }
 return 0;
 }catch(const std::exception& e){MessageBoxA(nullptr,e.what(),"Capture Lab source error",MB_OK|MB_ICONERROR);return 1;}
}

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
#include "capture_lab_win.hpp"
#include "primitives.hpp"
using Microsoft::WRL::ComPtr;
using namespace DirectX;
void ck(HRESULT hr,const char* why){if(FAILED(hr))throw std::runtime_error(why);}
LRESULT CALLBACK proc(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_DESTROY){PostQuitMessage(0);return 0;}return DefWindowProcW(h,m,w,l);}
struct Constants {XMFLOAT4X4 mvp;XMFLOAT4 color;};
static const char shader[]=R"(
cbuffer DrawConstants:register(b0){row_major float4x4 mvp;float4 tint;};
float4 vs(float3 p:POSITION):SV_Position{return mul(float4(p,1),mvp);}
float4 ps():SV_Target{return tint;}
)";
ComPtr<ID3DBlob> compile(const char* entry,const char* model){
 ComPtr<ID3DBlob> b,err;ck(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,entry,model,0,0,b.GetAddressOf(),err.GetAddressOf()),"shader compilation failed");return b;
}
std::vector<V> cube(){
 using namespace primitives;std::vector<V> v;V p[8]={{-.5f,-.5f,-.5f},{.5f,-.5f,-.5f},{.5f,.5f,-.5f},{-.5f,.5f,-.5f},{-.5f,-.5f,.5f},{.5f,-.5f,.5f},{.5f,.5f,.5f},{-.5f,.5f,.5f}};
 int faces[6][4]={{0,1,2,3},{4,5,6,7},{0,4,7,3},{1,5,6,2},{0,1,5,4},{3,2,6,7}};
 for(auto& f:faces)quad(v,p[f[0]],p[f[1]],p[f[2]],p[f[3]],{0,0,0});return v;
}
struct Geometry {ComPtr<ID3D11Buffer> vb;lab::Mesh captured;};
Geometry uploadAndObserve(ID3D11Device* dev,ID3D11DeviceContext* ctx,const std::vector<V>& v){
 if(v.size()>lab::maxVertices)throw std::runtime_error("lab mesh budget");
 Geometry g;D3D11_BUFFER_DESC desc{};desc.ByteWidth=UINT(v.size()*sizeof(V));desc.Usage=D3D11_USAGE_DEFAULT;desc.BindFlags=D3D11_BIND_VERTEX_BUFFER;
 D3D11_SUBRESOURCE_DATA init{};init.pSysMem=v.data();ck(dev->CreateBuffer(&desc,&init,g.vb.GetAddressOf()),"vertex buffer");
 // Read back the actual app-owned D3D11 buffer, not a screenshot.
 desc.Usage=D3D11_USAGE_STAGING;desc.BindFlags=0;desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
 ComPtr<ID3D11Buffer> stage;ck(dev->CreateBuffer(&desc,nullptr,stage.GetAddressOf()),"staging buffer");
 ctx->CopyResource(stage.Get(),g.vb.Get());D3D11_MAPPED_SUBRESOURCE map{};ck(ctx->Map(stage.Get(),0,D3D11_MAP_READ,0,&map),"vertex readback");
 g.captured.count=uint32_t(v.size());std::memcpy(g.captured.vertices,map.pData,v.size()*sizeof(V));ctx->Unmap(stage.Get(),0);return g;
}
int main(){try{
 constexpr UINT W=800,H=450;WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=L"LumenCaptureLabSource";wc.hCursor=LoadCursor(nullptr,IDC_ARROW);RegisterClassW(&wc);
 HWND hwnd=CreateWindowW(wc.lpszClassName,L"Lumen Capture Lab - D3D11 source (close to stop)",WS_OVERLAPPEDWINDOW&~WS_THICKFRAME,CW_USEDEFAULT,CW_USEDEFAULT,820,490,nullptr,nullptr,wc.hInstance,nullptr);if(!hwnd)throw std::runtime_error("window");
 DXGI_SWAP_CHAIN_DESC sd{};sd.BufferDesc.Width=W;sd.BufferDesc.Height=H;sd.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;sd.SampleDesc.Count=1;sd.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;sd.BufferCount=2;sd.OutputWindow=hwnd;sd.Windowed=TRUE;sd.SwapEffect=DXGI_SWAP_EFFECT_DISCARD;
 ComPtr<ID3D11Device> dev;ComPtr<ID3D11DeviceContext> ctx;ComPtr<IDXGISwapChain> swap;
 ck(D3D11CreateDeviceAndSwapChain(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&sd,swap.GetAddressOf(),dev.GetAddressOf(),nullptr,ctx.GetAddressOf()),"D3D11 device");
 ComPtr<ID3D11Texture2D> back,depth;ck(swap->GetBuffer(0,IID_PPV_ARGS(back.GetAddressOf())),"back buffer");
 ComPtr<ID3D11RenderTargetView> target;ck(dev->CreateRenderTargetView(back.Get(),nullptr,target.GetAddressOf()),"render target");
 D3D11_TEXTURE2D_DESC dd{};dd.Width=W;dd.Height=H;dd.MipLevels=dd.ArraySize=1;dd.Format=DXGI_FORMAT_D24_UNORM_S8_UINT;dd.SampleDesc.Count=1;dd.BindFlags=D3D11_BIND_DEPTH_STENCIL;ck(dev->CreateTexture2D(&dd,nullptr,depth.GetAddressOf()),"depth");
 ComPtr<ID3D11DepthStencilView> dsv;ck(dev->CreateDepthStencilView(depth.Get(),nullptr,dsv.GetAddressOf()),"depth view");
 auto vsb=compile("vs","vs_5_0"),psb=compile("ps","ps_5_0");ComPtr<ID3D11VertexShader> vs;ComPtr<ID3D11PixelShader> ps;
 ck(dev->CreateVertexShader(vsb->GetBufferPointer(),vsb->GetBufferSize(),nullptr,vs.GetAddressOf()),"vertex shader");ck(dev->CreatePixelShader(psb->GetBufferPointer(),psb->GetBufferSize(),nullptr,ps.GetAddressOf()),"pixel shader");
 D3D11_INPUT_ELEMENT_DESC element={"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0};ComPtr<ID3D11InputLayout> layout;ck(dev->CreateInputLayout(&element,1,vsb->GetBufferPointer(),vsb->GetBufferSize(),layout.GetAddressOf()),"input layout");
 D3D11_BUFFER_DESC cd{};cd.ByteWidth=sizeof(Constants);cd.Usage=D3D11_USAGE_DEFAULT;cd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;ComPtr<ID3D11Buffer> cb;ck(dev->CreateBuffer(&cd,nullptr,cb.GetAddressOf()),"constants");
 D3D11_RASTERIZER_DESC rd{};rd.FillMode=D3D11_FILL_SOLID;rd.CullMode=D3D11_CULL_NONE;rd.DepthClipEnable=TRUE;ComPtr<ID3D11RasterizerState> raster;ck(dev->CreateRasterizerState(&rd,raster.GetAddressOf()),"raster state");
 Geometry geom[2]={uploadAndObserve(dev.Get(),ctx.Get(),cube()),uploadAndObserve(dev.Get(),ctx.Get(),primitives::wedge(true))};
 lab::Channel channel;if(!channel.open(true))throw std::runtime_error("shared memory");
 lab::Frame frame;frame.meshes[0]=geom[0].captured;frame.meshes[1]=geom[1].captured;
 Scene world=demo();frame.p=world.p;frame.r=world.r;frame.u=world.u;frame.f=world.f;frame.sun=world.sun;frame.fov=world.fov;
 auto start=std::chrono::steady_clock::now();ShowWindow(hwnd,SW_SHOW);
 for(bool running=true;running;){
  MSG msg;while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){if(msg.message==WM_QUIT)running=false;TranslateMessage(&msg);DispatchMessageW(&msg);}if(!running)break;
  float t=std::chrono::duration<float>(std::chrono::steady_clock::now()-start).count();
  Part& moving=world.parts[4];moving.r={std::cos(t),0,-std::sin(t)};moving.b={std::sin(t),0,std::cos(t)};
  auto* rt=target.Get();ctx->OMSetRenderTargets(1,&rt,dsv.Get());float clear[]={.06f,.09f,.14f,1};ctx->ClearRenderTargetView(rt,clear);ctx->ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH|D3D11_CLEAR_STENCIL,1,0);
  D3D11_VIEWPORT vp{0,0,float(W),float(H),0,1};ctx->RSSetViewports(1,&vp);ctx->RSSetState(raster.Get());ctx->IASetInputLayout(layout.Get());ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);ctx->VSSetShader(vs.Get(),nullptr,0);ctx->PSSetShader(ps.Get(),nullptr,0);auto* cbuf=cb.Get();ctx->VSSetConstantBuffers(0,1,&cbuf);ctx->PSSetConstantBuffers(0,1,&cbuf);
  XMMATRIX view=XMMatrixLookToRH(XMVectorSet(frame.p.x,frame.p.y,frame.p.z,1),XMVectorSet(frame.f.x,frame.f.y,frame.f.z,0),XMVectorSet(frame.u.x,frame.u.y,frame.u.z,0));
  XMMATRIX proj=XMMatrixPerspectiveFovRH(XMConvertToRadians(frame.fov),float(W)/H,.05f,200.f);
  frame.partCount=0;
  for(size_t i=0;i<world.parts.size();++i){
   Part p=world.parts[i];unsigned mesh=i==5?1:0;p.shape=float(mesh+3);
   XMMATRIX model=XMMatrixSet(p.r.x*p.s.x,p.r.y*p.s.x,p.r.z*p.s.x,0,p.u.x*p.s.y,p.u.y*p.s.y,p.u.z*p.s.y,0,p.b.x*p.s.z,p.b.y*p.s.z,p.b.z*p.s.z,0,p.p.x,p.p.y,p.p.z,1);
   Constants c{};XMStoreFloat4x4(&c.mvp,model*view*proj);c.color={p.c.x,p.c.y,p.c.z,1};ctx->UpdateSubresource(cb.Get(),0,nullptr,&c,0,0);
   auto* vb=geom[mesh].vb.Get();UINT stride=sizeof(V),off=0;ctx->IASetVertexBuffers(0,1,&vb,&stride,&off);ctx->Draw(geom[mesh].captured.count,0);
   // Explicit metadata from this app's known draw constants; no attempt
   // to decode arbitrary unknown shaders or read game memory.
   frame.parts[frame.partCount++]=p;
  }
  ++frame.seq;frame.tick=GetTickCount64();channel.write(frame);ck(swap->Present(1,0),"present");
 }
 return 0;
 }catch(const std::exception& e){MessageBoxA(nullptr,e.what(),"Capture Lab source error",MB_OK|MB_ICONERROR);return 1;}
}

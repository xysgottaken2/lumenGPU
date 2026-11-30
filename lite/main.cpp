#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <d3dcompiler.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/base.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
#include <cwchar>

using namespace winrt;
using namespace winrt::Windows::Graphics;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using Clock=std::chrono::steady_clock;

struct Params {
    float pixel[2],sourcePixel[2];
    uint32_t frame,rays,steps,flags;
    float strength,temporal,sunAngles[2];
};
static_assert(sizeof(Params)==48);
struct Target {
    com_ptr<ID3D11Texture2D> texture;
    com_ptr<ID3D11ShaderResourceView> srv;
    com_ptr<ID3D11RenderTargetView> rtv;
};
struct Monitor { HMONITOR handle; RECT rect; bool primary; };
BOOL CALLBACK enumMonitor(HMONITOR m,HDC,LPRECT,LPARAM p) {
    MONITORINFO info{sizeof(info)};
    if(GetMonitorInfoW(m,&info))
        reinterpret_cast<std::vector<Monitor>*>(p)->push_back({m,info.rcMonitor,(info.dwFlags&MONITORINFOF_PRIMARY)!=0});
    return TRUE;
}
struct App {
    HWND hwnd{};
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    com_ptr<IDXGISwapChain> swap;
    com_ptr<ID3D11RenderTargetView> back;
    com_ptr<ID3D11VertexShader> vertex;
    com_ptr<ID3D11PixelShader> clean,trace,present;
    com_ptr<ID3D11SamplerState> sampler;
    com_ptr<ID3D11Buffer> constants;
    IDirect3DDevice captureDevice{nullptr};
    GraphicsCaptureItem item{nullptr};
    Direct3D11CaptureFramePool pool{nullptr};
    GraphicsCaptureSession session{nullptr};
    Target source,guide[2],accum[2];
    SizeInt32 poolSize{};
    UINT sw=0,sh=0,iw=0,ih=0,ww=0,wh=0;
    uint32_t flags=1|2|4|8|16,sequence=0;
    int quality=1,readIndex=0;
    float strength=1.f,azimuth=-1.15f,elevation=.65f;
    int bounceOverride=0;
    Clock::time_point lastRender{};
    bool reset=true,paused=false,original=false,debug=false,fullscreen=false,dirty=true;
    WINDOWPLACEMENT oldPlacement{sizeof(WINDOWPLACEMENT)};
    DWORD oldStyle=0;
    std::filesystem::path shaderPath;
    unsigned frames=0;
    Clock::time_point stats=Clock::now();

    Target makeTarget(UINT w,UINT h,DXGI_FORMAT fmt,bool render) {
        Target t;
        D3D11_TEXTURE2D_DESC d{};
        d.Width=w;d.Height=h;d.MipLevels=d.ArraySize=1;d.Format=fmt;
        d.SampleDesc.Count=1;d.Usage=D3D11_USAGE_DEFAULT;
        d.BindFlags=D3D11_BIND_SHADER_RESOURCE|(render?D3D11_BIND_RENDER_TARGET:0);
        check_hresult(device->CreateTexture2D(&d,nullptr,t.texture.put()));
        check_hresult(device->CreateShaderResourceView(t.texture.get(),nullptr,t.srv.put()));
        if(render)check_hresult(device->CreateRenderTargetView(t.texture.get(),nullptr,t.rtv.put()));
        return t;
    }
    com_ptr<ID3DBlob> compile(const char* entry,const char* profile) {
        com_ptr<ID3DBlob> code,err;
        HRESULT hr=D3DCompileFromFile(shaderPath.c_str(),nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,
            entry,profile,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,code.put(),err.put());
        if(FAILED(hr)) {
            if(err)std::cerr<<static_cast<const char*>(err->GetBufferPointer())<<"\n";
            check_hresult(hr);
        }
        return code;
    }
    void init(HWND window,HMONITOR monitor) {
        hwnd=window;
        wchar_t exe[32768]{};
        GetModuleFileNameW(nullptr,exe,32768);
        shaderPath=std::filesystem::path(exe).parent_path()/L"lite.hlsl";
        DXGI_SWAP_CHAIN_DESC sc{};
        sc.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
        sc.SampleDesc.Count=1;sc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
        sc.BufferCount=2;sc.OutputWindow=hwnd;sc.Windowed=TRUE;sc.SwapEffect=DXGI_SWAP_EFFECT_DISCARD;
        D3D_FEATURE_LEVEL level;
        const D3D_FEATURE_LEVEL levels[]={D3D_FEATURE_LEVEL_11_0};
        check_hresult(D3D11CreateDeviceAndSwapChain(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,levels,1,D3D11_SDK_VERSION,&sc,swap.put(),
            device.put(),&level,context.put()));
        auto v=compile("vs","vs_5_0");
        check_hresult(device->CreateVertexShader(v->GetBufferPointer(),v->GetBufferSize(),nullptr,vertex.put()));
        auto makePS=[&](const char* name,com_ptr<ID3D11PixelShader>& out){
            auto b=compile(name,"ps_5_0");
            check_hresult(device->CreatePixelShader(b->GetBufferPointer(),b->GetBufferSize(),nullptr,out.put()));
        };
        makePS("clean",clean);makePS("trace",trace);makePS("present",present);
        D3D11_SAMPLER_DESC sd{};
        sd.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;sd.MaxLOD=D3D11_FLOAT32_MAX;
        check_hresult(device->CreateSamplerState(&sd,sampler.put()));
        D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(Params);bd.Usage=D3D11_USAGE_DEFAULT;bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        check_hresult(device->CreateBuffer(&bd,nullptr,constants.put()));
        if(!GraphicsCaptureSession::IsSupported())throw std::runtime_error("Windows Graphics Capture is unavailable.");
        auto dxgi=device.as<IDXGIDevice>();
        com_ptr<::IInspectable> inspect;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(),inspect.put()));
        captureDevice=inspect.as<IDirect3DDevice>();
        auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
        check_hresult(interop->CreateForMonitor(monitor,guid_of<IGraphicsCaptureItem>(),put_abi(item)));
        poolSize=item.Size();
        pool=Direct3D11CaptureFramePool::CreateFreeThreaded(captureDevice,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,poolSize);
        session=pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        session.StartCapture();
    }
    void unbind() {
        ID3D11ShaderResourceView* nulls[3]={nullptr,nullptr,nullptr};
        context->PSSetShaderResources(0,3,nulls);context->OMSetRenderTargets(0,nullptr,nullptr);
    }
    void resizeOutput() {
        RECT r{};GetClientRect(hwnd,&r);UINT w=UINT(std::max(0L,r.right-r.left)),h=UINT(std::max(0L,r.bottom-r.top));
        if(!w||!h||(w==ww&&h==wh&&back))return;
        unbind();back=nullptr;
        check_hresult(swap->ResizeBuffers(0,w,h,DXGI_FORMAT_UNKNOWN,0));
        com_ptr<ID3D11Texture2D> t;check_hresult(swap->GetBuffer(0,IID_PPV_ARGS(t.put())));
        check_hresult(device->CreateRenderTargetView(t.get(),nullptr,back.put()));
        ww=w;wh=h;dirty=true;
    }
    void resizeInternal() {
        if(!sw||!sh)return;
        const float scale[]={.33f,.5f,.67f,1.f};
        UINT w=std::max(1u,UINT(sw*scale[quality])),h=std::max(1u,UINT(sh*scale[quality]));
        // Bound cost on 4K+ monitors.
        float cap=std::min(1.f,std::min(1920.f/w,1080.f/h));w=std::max(1u,UINT(w*cap));h=std::max(1u,UINT(h*cap));
        if(w==iw&&h==ih&&guide[0].texture)return;
        unbind();iw=w;ih=h;
        for(auto& t:guide)t=makeTarget(w,h,DXGI_FORMAT_R16G16B16A16_FLOAT,true);
        for(auto& t:accum)t=makeTarget(w,h,DXGI_FORMAT_R16G16B16A16_FLOAT,true);
        const float zero[4]{};for(auto& t:guide)context->ClearRenderTargetView(t.rtv.get(),zero);
        for(auto& t:accum)context->ClearRenderTargetView(t.rtv.get(),zero);
        readIndex=0;reset=true;dirty=true;
    }
    bool receive() {
        auto f=pool.TryGetNextFrame();if(!f)return false;
        auto size=f.ContentSize();if(size.Width<=0||size.Height<=0){f.Close();return false;}
        if(size.Width!=poolSize.Width||size.Height!=poolSize.Height){
            f.Close();poolSize=size;pool.Recreate(captureDevice,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
            reset=true;return false;
        }
        auto access=f.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        com_ptr<ID3D11Texture2D> t;check_hresult(access->GetInterface(IID_PPV_ARGS(t.put())));
        D3D11_TEXTURE2D_DESC d{};t->GetDesc(&d);
        UINT w=UINT(size.Width),h=UINT(size.Height);
        if(w>d.Width||h>d.Height){f.Close();return false;}
        if(sw!=w||sh!=h||!source.texture){unbind();sw=w;sh=h;source=makeTarget(w,h,DXGI_FORMAT_B8G8R8A8_UNORM,false);reset=true;}
        if(!paused||!sequence){
            unbind();D3D11_BOX box{0,0,0,w,h,1};
            context->CopySubresourceRegion(source.texture.get(),0,0,0,0,t.get(),0,&box);
            dirty=true;
        }
        f.Close();resizeInternal();return true;
    }
    void draw(ID3D11RenderTargetView* dst,UINT w,UINT h,ID3D11PixelShader* ps,
              ID3D11ShaderResourceView* a,ID3D11ShaderResourceView* b,const Params& p,
              ID3D11ShaderResourceView* c=nullptr) {
        unbind();
        D3D11_VIEWPORT vp{0,0,float(w),float(h),0,1};
        context->RSSetViewports(1,&vp);context->OMSetRenderTargets(1,&dst,nullptr);
        context->IASetInputLayout(nullptr);context->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        context->VSSetShader(vertex.get(),nullptr,0);context->PSSetShader(ps,nullptr,0);
        ID3D11ShaderResourceView* views[]={a,b,c};context->PSSetShaderResources(0,3,views);
        auto samp=sampler.get();context->PSSetSamplers(0,1,&samp);
        context->UpdateSubresource(constants.get(),0,nullptr,&p,0,0);
        auto cb=constants.get();context->PSSetConstantBuffers(0,1,&cb);
        context->Draw(3,0);unbind();
    }
    void render() {
        resizeOutput();if(!back||!source.texture||!guide[0].texture)return;
        auto nowRender=Clock::now();
        if(!dirty&&(!(flags&16)||nowRender-lastRender<std::chrono::milliseconds(33)))return;
        lastRender=nowRender;
        resizeInternal();
        const uint32_t rayCounts[]={1,1,2,2},stepCounts[]={8,12,16,24};
        const uint32_t oldRays[]={2,4,6,8},oldSteps[]={5,8,10,12};
        bool legacy=(flags&128)!=0;
        uint32_t renderFlags=flags;
        if(bounceOverride==2||(bounceOverride==0&&quality>=2))renderFlags|=1024;
        Params p{{1.f/iw,1.f/ih},{1.f/sw,1.f/sh},sequence++,legacy?oldRays[quality]:rayCounts[quality],legacy?oldSteps[quality]:stepCounts[quality],
            renderFlags,strength,.82f,{azimuth,elevation}};
        if(reset){
            p.flags&=~16u;
            const float black[4]{};
            for(auto& t:accum)context->ClearRenderTargetView(t.rtv.get(),black);
        }
        int writeIndex=1-readIndex;
        // Each new frame is relit independently from zero radiance; history is only a denoiser.
        draw(guide[writeIndex].rtv.get(),iw,ih,clean.get(),source.srv.get(),nullptr,p);
        draw(accum[writeIndex].rtv.get(),iw,ih,trace.get(),guide[writeIndex].srv.get(),
            accum[readIndex].srv.get(),p,guide[readIndex].srv.get());
        readIndex=writeIndex;reset=false;
        if(original)p.flags|=32;else if(debug)p.flags|=64;
        bool showGuide=!original&&(debug||(flags&256));
        draw(back.get(),ww,wh,present.get(),showGuide?guide[readIndex].srv.get():accum[readIndex].srv.get(),source.srv.get(),p);
        HRESULT hr=swap->Present(1,0);
        if(FAILED(hr))check_hresult(hr);
        dirty=false;frames++;
        auto now=Clock::now();double dt=std::chrono::duration<double>(now-stats).count();
        if(dt>=1){
            std::wstring title=L"Lumen Universal Lite 0.2 | "+std::wstring(legacy?L"Legacy":L"Reconstruct")+L" | "+std::to_wstring(iw)+L"x"+std::to_wstring(ih)+
                L" | "+std::to_wstring(int(frames/dt+.5))+L" processed FPS | F1 original, F8 mode, F9 albedo, F10 black";
            SetWindowTextW(hwnd,title.c_str());frames=0;stats=now;
        }
    }
    void full() {
        if(!fullscreen){
            oldStyle=DWORD(GetWindowLongPtrW(hwnd,GWL_STYLE));GetWindowPlacement(hwnd,&oldPlacement);
            MONITORINFO mi{sizeof(mi)};GetMonitorInfoW(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST),&mi);
            SetWindowLongPtrW(hwnd,GWL_STYLE,oldStyle&~WS_OVERLAPPEDWINDOW);
            SetWindowPos(hwnd,HWND_TOP,mi.rcMonitor.left,mi.rcMonitor.top,mi.rcMonitor.right-mi.rcMonitor.left,
                mi.rcMonitor.bottom-mi.rcMonitor.top,SWP_FRAMECHANGED);fullscreen=true;
        }else{
            SetWindowLongPtrW(hwnd,GWL_STYLE,oldStyle);SetWindowPlacement(hwnd,&oldPlacement);
            SetWindowPos(hwnd,nullptr,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_NOZORDER|SWP_FRAMECHANGED);fullscreen=false;
        }
        dirty=true;
    }
    void key(WPARAM k) {
        if(k>='1'&&k<='4'){quality=int(k-'1');resizeInternal();}
        else if(k==VK_F1)original=!original;
        else if(k==VK_F2)debug=!debug;
        else if(k==VK_F3)flags^=1;
        else if(k==VK_F4)flags^=2;
        else if(k==VK_F5)flags^=4;
        else if(k==VK_F6)flags^=8;
        else if(k==VK_F7)flags^=16;
        else if(k==VK_F8){flags^=128;flags&=~(256u|512u);original=false;debug=false;}
        else if(k==VK_F9){flags^=256;original=false;debug=false;}
        else if(k==VK_F10){flags^=512;flags&=~(128u|256u);original=false;debug=false;}
        else if(k=='B')bounceOverride=(bounceOverride+1)%3;
        else if(k==VK_LEFT)azimuth-=.15f;
        else if(k==VK_RIGHT)azimuth+=.15f;
        else if(k==VK_UP)elevation=std::min(1.5f,elevation+.1f);
        else if(k==VK_DOWN)elevation=std::max(-1.5f,elevation-.1f);
        else if(k==VK_F11)full();
        else if(k=='P')paused=!paused;
        else if(k==VK_OEM_PLUS||k==VK_ADD)strength=std::min(1.5f,strength+.1f);
        else if(k==VK_OEM_MINUS||k==VK_SUBTRACT)strength=std::max(0.f,strength-.1f);
        else if(k==VK_ESCAPE&&fullscreen)full();
        else return;
        reset=true;dirty=true;
    }
    void close() {
        if(session){session.Close();session=nullptr;}
        if(pool){pool.Close();pool=nullptr;}
    }
};
LRESULT CALLBACK proc(HWND h,UINT msg,WPARAM w,LPARAM l) {
    auto a=reinterpret_cast<App*>(GetWindowLongPtrW(h,GWLP_USERDATA));
    if(msg==WM_KEYDOWN&&a&&!(l&(1LL<<30))){try{a->key(w);}catch(...){PostQuitMessage(1);}return 0;}
    if(msg==WM_SIZE&&a){a->dirty=true;return 0;}
    if(msg==WM_DESTROY){PostQuitMessage(0);return 0;}
    return DefWindowProcW(h,msg,w,l);
}
int wmain(int argc,wchar_t** argv) {
    try {
        init_apartment(apartment_type::multi_threaded);
        std::vector<Monitor> monitors;EnumDisplayMonitors(nullptr,nullptr,enumMonitor,reinterpret_cast<LPARAM>(&monitors));
        std::stable_sort(monitors.begin(),monitors.end(),[](const Monitor& a,const Monitor& b){return a.primary&&!b.primary;});
        if(monitors.empty())throw std::runtime_error("No monitor found.");
        for(size_t i=0;i<monitors.size();++i)std::wcout<<i<<L": "<<monitors[i].rect.right-monitors[i].rect.left<<L"x"<<monitors[i].rect.bottom-monitors[i].rect.top<<(monitors[i].primary?L" (primary)":L"")<<L"\n";
        if(argc>1&&std::wstring(argv[1])==L"--list")return 0;
        size_t index=argc>1?std::stoul(argv[1]):0;
        if(index>=monitors.size())throw std::runtime_error("Invalid monitor index. Use --list.");
        auto target=monitors[index];auto output=monitors[monitors.size()>1?(index+1)%monitors.size():index];
        App a;
        WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=GetModuleHandleW(nullptr);
        wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);wc.lpszClassName=L"LumenLite02";
        if(!RegisterClassW(&wc))throw std::runtime_error("Could not register window.");
        HWND h=CreateWindowW(wc.lpszClassName,L"Lumen Universal Lite 0.2",WS_OVERLAPPEDWINDOW,
            output.rect.left+40,output.rect.top+40,std::min(1100L,output.rect.right-output.rect.left-40),
            std::min(720L,output.rect.bottom-output.rect.top-40),nullptr,nullptr,wc.hInstance,nullptr);
        if(!h)throw std::runtime_error("Could not create output window.");
        SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(&a));
        ShowWindow(h,SW_SHOW);
        // Supported WGC output exclusion (Windows 10 2004+). Never capture our output on purpose.
        DWORD affinity=0;
        if(!SetWindowDisplayAffinity(h,0x11)||(GetWindowDisplayAffinity(h,&affinity)&&affinity!=0x11)){
            DestroyWindow(h);
            throw std::runtime_error("Output capture exclusion unavailable; Windows 10 2004 or newer is required.");
        }
        a.init(h,target.handle);
        MSG msg{};bool run=true;
        while(run){
            while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){
                if(msg.message==WM_QUIT){run=false;break;}
                TranslateMessage(&msg);DispatchMessageW(&msg);
            }
            if(!run)break;
            a.receive();
            if(!IsIconic(h))a.render();
            Sleep(2);
        }
        a.close();
        return 0;
    }catch(const hresult_error& e){
        std::wcerr<<e.message().c_str()<<L"\n";MessageBoxW(nullptr,e.message().c_str(),L"Lumen Lite error",MB_ICONERROR);return 1;
    }catch(const std::exception& e){
        std::cerr<<e.what()<<"\n";MessageBoxA(nullptr,e.what(),"Lumen Lite error",MB_ICONERROR);return 1;
    }
}

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <tlhelp32.h>
#include <filesystem>
#include <vector>
#include <memory>
#include <cwchar>
#include "capture_lab_win.hpp"
namespace {
HWND apiBox,targetBox,status;HFONT font,big;HBRUSH bg;HANDLE viewer;std::filesystem::path root;
struct Target{DWORD pid;uint32_t api;std::wstring name;};std::vector<Target> targets;
const wchar_t* apis[]={L"Auto (cooperative)",L"DirectX 11",L"Vulkan (resource test)",L"DirectX 9 - planned",L"DirectX 10 - planned",L"DirectX 12 - planned",L"OpenGL - planned",L"Roblox Studio (exporter)",L"Minecraft Java (Fabric)",L"Roblox Player - pending approval"};
void message(const wchar_t* s){SetWindowTextW(status,s);}
void add(Target t){auto s=t.name+(t.pid?L" | PID "+std::to_wstring(t.pid):L" | start new");SendMessageW(targetBox,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(s.c_str()));targets.push_back(t);}
void refresh(){
 targets.clear();SendMessageW(targetBox,CB_RESETCONTENT,0,0);int a=int(SendMessageW(apiBox,CB_GETCURSEL,0,0));
 if(a>=7){if(a==7||a==8){add({0,100,a==7?L"Roblox Studio exporter":L"Minecraft Fabric exporter"});SendMessageW(targetBox,CB_SETCURSEL,0,0);message(a==7?L"Install the Studio exporter, then Play.":L"Install the Fabric mod, enter a private world, press F8.");}else message(L"Roblox Player integration unavailable; awaiting a supported interface.");return;}
 if(a==0||a==1)add({0,lab::dx11,L"LumenCaptureLab.exe"});
 if(a==0||a==2)add({0,lab::vulkan,L"LumenVulkanLab.exe"});
 HANDLE snap=CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS,0);
 if(snap!=INVALID_HANDLE_VALUE){PROCESSENTRY32W e{};e.dwSize=sizeof(e);if(Process32FirstW(snap,&e))do{
  uint32_t kind=0;if(_wcsicmp(e.szExeFile,L"LumenCaptureLab.exe")==0)kind=lab::dx11;else if(_wcsicmp(e.szExeFile,L"LumenVulkanLab.exe")==0)kind=lab::vulkan;
  if(!kind||(a==1&&kind!=lab::dx11)||(a==2&&kind!=lab::vulkan)||a>2)continue;
  lab::Channel c;auto frame=std::make_unique<lab::Frame>();if(c.open(false,e.th32ProcessID,L"Frame")&&c.read(*frame)&&lab::valid(*frame)&&frame->sourcePid==e.th32ProcessID&&frame->api==kind&&GetTickCount64()-frame->tick<2000)add({e.th32ProcessID,kind,e.szExeFile});
 }while(Process32NextW(snap,&e));CloseHandle(snap);}
 if(!targets.empty())SendMessageW(targetBox,CB_SETCURSEL,0,0);message(a>2?L"Adapter not implemented.":L"Select a cooperating source. No external game attachment.");
}
bool spawn(const std::filesystem::path& path,const std::wstring& args,PROCESS_INFORMATION& pi){
 if(!std::filesystem::exists(path))return false;std::wstring cmd=L"\""+path.wstring()+L"\" "+args;STARTUPINFOW si{};si.cb=sizeof(si);
 return CreateProcessW(path.c_str(),cmd.data(),nullptr,nullptr,FALSE,CREATE_NEW_PROCESS_GROUP,nullptr,root.c_str(),&si,&pi)!=FALSE;
}
void launch(){
 if(viewer){if(WaitForSingleObject(viewer,0)==WAIT_TIMEOUT){message(L"Close the current renderer before launching another.");return;}CloseHandle(viewer);viewer=nullptr;}
 int i=int(SendMessageW(targetBox,CB_GETCURSEL,0,0));if(i<0||size_t(i)>=targets.size()){message(L"Select a supported source.");return;}
 Target t=targets[i];PROCESS_INFORMATION src{},dst{};
 if(t.api==100){
  if(!spawn(root/L"LumenBridge.exe",L"",src)){message(L"Local bridge unavailable.");return;}
  CloseHandle(src.hThread);
  if(!spawn(root/L"LumenGPU.exe",L"",dst)){CloseHandle(src.hProcess);message(L"Renderer unavailable. Close the bridge console.");return;}
  CloseHandle(src.hProcess);CloseHandle(dst.hThread);viewer=dst.hProcess;
  message(L"Local bridge started. Enable the exporter in your game. Close bridge when done.");return;
 }
 if(!t.pid){if(!spawn(root/t.name,L"",src)){message(L"Source executable unavailable.");return;}t.pid=src.dwProcessId;CloseHandle(src.hThread);CloseHandle(src.hProcess);}
 if(!spawn(root/L"LumenGPU.exe",L"--capture-lab "+std::to_wstring(t.pid),dst)){message(L"Could not launch DXR renderer.");return;}CloseHandle(dst.hThread);viewer=dst.hProcess;message(L"F2 in Lumen: WASD + mouse. Esc releases.");
}
HWND ctl(HWND h,const wchar_t* type,const wchar_t* title,DWORD style,int x,int y,int width,int height,int id=0){auto c=CreateWindowW(type,title,WS_CHILD|WS_VISIBLE|style,x,y,width,height,h,reinterpret_cast<HMENU>(INT_PTR(id)),GetModuleHandleW(nullptr),nullptr);SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(font),TRUE);return c;}
LRESULT CALLBACK wnd(HWND h,UINT m,WPARAM w,LPARAM l){
 switch(m){
 case WM_CREATE:{
  auto a=ctl(h,L"STATIC",L"LUMEN UNIVERSAL",0,32,24,480,42);SendMessageW(a,WM_SETFONT,reinterpret_cast<WPARAM>(big),TRUE);
  ctl(h,L"STATIC",L"0.4 preview / LumenSDK / DX12 + DXR output",0,34,72,485,25);
  ctl(h,L"STATIC",L"SOURCE GRAPHICS API",0,34,115,460,24);apiBox=ctl(h,L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL|WS_TABSTOP,34,140,475,230,10);
  for(auto n:apis)SendMessageW(apiBox,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(n));SendMessageW(apiBox,CB_SETCURSEL,0,0);
  ctl(h,L"STATIC",L"TARGET APPLICATION / PROCESS",0,34,190,460,24);targetBox=ctl(h,L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL|WS_TABSTOP,34,215,475,210,11);
  ctl(h,L"BUTTON",L"Refresh sources",BS_PUSHBUTTON|WS_TABSTOP,34,264,170,38,12);ctl(h,L"BUTTON",L"Launch Lumen",BS_DEFPUSHBUTTON|WS_TABSTOP,217,264,292,38,13);
  status=ctl(h,L"STATIC",L"",SS_LEFT,34,320,475,65);refresh();return 0;}
 case WM_COMMAND:if(LOWORD(w)==10&&HIWORD(w)==CBN_SELCHANGE)refresh();else if(LOWORD(w)==12)refresh();else if(LOWORD(w)==13)launch();return 0;
 case WM_CTLCOLORSTATIC:SetTextColor(reinterpret_cast<HDC>(w),RGB(231,222,249));SetBkColor(reinterpret_cast<HDC>(w),RGB(24,21,33));return reinterpret_cast<LRESULT>(bg);
 case WM_DESTROY:if(viewer)CloseHandle(viewer);PostQuitMessage(0);return 0;
 }return DefWindowProcW(h,m,w,l);
}}
int main(){wchar_t exe[32768]{};GetModuleFileNameW(nullptr,exe,32768);root=std::filesystem::path(exe).parent_path();
 bg=CreateSolidBrush(RGB(24,21,33));font=CreateFontW(-17,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");big=CreateFontW(-30,0,0,0,FW_BOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
 WNDCLASSW c{};c.lpfnWndProc=wnd;c.hInstance=GetModuleHandleW(nullptr);c.hCursor=LoadCursor(nullptr,IDC_ARROW);c.hbrBackground=bg;c.lpszClassName=L"LumenUniversalLauncher04";RegisterClassW(&c);
 HWND h=CreateWindowW(c.lpszClassName,L"Lumen Universal 0.4 preview",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,560,440,nullptr,nullptr,c.hInstance,nullptr);if(!h)return 1;ShowWindow(h,SW_SHOW);MSG msg;while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}DeleteObject(font);DeleteObject(big);DeleteObject(bg);return 0;}

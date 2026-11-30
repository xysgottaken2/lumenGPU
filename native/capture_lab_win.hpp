#pragma once
#include "capture_lab.hpp"
#include <windows.h>
#include <string>
#include <algorithm>
#include <cstddef>
namespace lab {
template<class T>struct Shared{
 HANDLE map=nullptr,mutex=nullptr;T* view=nullptr;
 Shared()=default;Shared(const Shared&)=delete;Shared& operator=(const Shared&)=delete;
 ~Shared(){close();}
 void close(){if(view)UnmapViewOfFile(view);if(map)CloseHandle(map);if(mutex)CloseHandle(mutex);view=nullptr;map=nullptr;mutex=nullptr;}
 bool open(bool writer,DWORD pid,const wchar_t* kind){
  close();if(!pid)return false;auto name=L"Local\\LumenUniversal03."+std::to_wstring(pid)+L"."+kind;auto mn=name+L".Mutex";
  mutex=writer?CreateMutexW(nullptr,FALSE,mn.c_str()):OpenMutexW(SYNCHRONIZE|MUTEX_MODIFY_STATE,FALSE,mn.c_str());if(!mutex)return false;
  map=writer?CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,DWORD(sizeof(T)),name.c_str()):OpenFileMappingW(FILE_MAP_READ,FALSE,name.c_str());
  if(!map){close();return false;}view=static_cast<T*>(MapViewOfFile(map,writer?FILE_MAP_WRITE:FILE_MAP_READ,0,0,sizeof(T)));if(!view){close();return false;}return true;
 }
 bool acquire(){DWORD w=WaitForSingleObject(mutex,5);return w==WAIT_OBJECT_0||w==WAIT_ABANDONED;}
 bool write(const T& a,size_t n=sizeof(T)){if(!view||n>sizeof(T)||!acquire())return false;std::memcpy(view,&a,n);ReleaseMutex(mutex);return true;}
 bool read(T& a,size_t n=sizeof(T)){if(!view||n>sizeof(T)||!acquire())return false;std::memcpy(&a,view,n);ReleaseMutex(mutex);return true;}
};
using Channel=Shared<Frame>;using InputChannel=Shared<Controls>;
constexpr size_t poseBytes=offsetof(Frame,meshes);
inline uint32_t keys(HWND h){
 if(!h||GetForegroundWindow()!=h)return 0;
 auto down=[](int k){return (GetAsyncKeyState(k)&0x8000)!=0;};
 return (down('W')?W:0)|(down('A')?A:0)|(down('S')?S:0)|(down('D')?D:0)|(down(VK_LEFT)?Left:0)|(down(VK_RIGHT)?Right:0)|(down(VK_UP)?Up:0)|(down(VK_DOWN)?Down:0)|(down('P')?Pause:0)|(down('T')?Texture:0);
}
struct Remote{
 InputChannel channel;int64_t x=0,y=0;DWORD viewer=0;bool fresh=false;
 uint32_t poll(DWORD pid,int& dx,int& dy){
  dx=dy=0;if(!channel.view&&!channel.open(false,pid,L"Controls"))return 0;
  Controls c{};if(!channel.read(c)||!c.tick||GetTickCount64()-c.tick>250){fresh=false;return 0;}
  if(fresh&&viewer==c.viewerPid){dx=int(std::clamp(double(c.mouseX)-double(x),-2000.,2000.));dy=int(std::clamp(double(c.mouseY)-double(y),-2000.,2000.));}x=c.mouseX;y=c.mouseY;viewer=c.viewerPid;fresh=true;return c.keys&1023u;
 }
};
}

#pragma once
#include "capture_lab.hpp"
#include <windows.h>
namespace lab {
struct Channel {
 HANDLE map=nullptr,mutex=nullptr;Frame* view=nullptr;
 Channel()=default;Channel(const Channel&)=delete;Channel& operator=(const Channel&)=delete;
 ~Channel(){close();}
 void close(){if(view)UnmapViewOfFile(view);if(map)CloseHandle(map);if(mutex)CloseHandle(mutex);view=nullptr;map=nullptr;mutex=nullptr;}
 bool open(bool writer){
  close();
  mutex=writer?CreateMutexW(nullptr,FALSE,mutexName):OpenMutexW(SYNCHRONIZE|MUTEX_MODIFY_STATE,FALSE,mutexName);
  if(!mutex)return false;
  map=writer?CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,DWORD(sizeof(Frame)),mappingName):OpenFileMappingW(FILE_MAP_READ,FALSE,mappingName);
  if(!map){close();return false;}
  view=static_cast<Frame*>(MapViewOfFile(map,writer?FILE_MAP_WRITE:FILE_MAP_READ,0,0,sizeof(Frame)));
  if(!view){close();return false;}return true;
 }
 bool acquire(){DWORD w=WaitForSingleObject(mutex,5);return w==WAIT_OBJECT_0||w==WAIT_ABANDONED;}
 bool write(const Frame& a){if(!view||!acquire())return false;std::memcpy(view,&a,sizeof(a));ReleaseMutex(mutex);return true;}
 bool read(Frame& a){if(!view||!acquire())return false;std::memcpy(&a,view,sizeof(a));ReleaseMutex(mutex);return true;}
};
}

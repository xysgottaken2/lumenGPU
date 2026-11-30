#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define VK_NO_PROTOTYPES
#include <windows.h>
#include <vulkan/vulkan.h>
#include <chrono>
#include <thread>
#include <memory>
#include "capture_lab_win.hpp"
#include "primitives.hpp"
void ck(VkResult r,const char* s){if(r!=VK_SUCCESS)throw std::runtime_error(s);}
struct Vulkan {
 HMODULE dll=nullptr;VkInstance instance=VK_NULL_HANDLE;VkDevice device=VK_NULL_HANDLE;VkPhysicalDevice physical=VK_NULL_HANDLE;VkQueue queue=VK_NULL_HANDLE;uint32_t family=0;
 PFN_vkGetInstanceProcAddr gip=nullptr;PFN_vkGetDeviceProcAddr gdp=nullptr;PFN_vkDestroyInstance di=nullptr;PFN_vkDestroyDevice dd=nullptr;
 template<class T>T fn(const char* n){auto f=reinterpret_cast<T>(gip(instance,n));if(!f)throw std::runtime_error(n);return f;}
 template<class T>T df(const char* n){auto f=reinterpret_cast<T>(gdp(device,n));if(!f)throw std::runtime_error(n);return f;}
 ~Vulkan(){if(device&&dd)dd(device,nullptr);if(instance&&di)di(instance,nullptr);if(dll)FreeLibrary(dll);}
 void init(){
  dll=LoadLibraryExW(L"vulkan-1.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);if(!dll)throw std::runtime_error("Vulkan runtime missing");
  gip=reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetProcAddress(dll,"vkGetInstanceProcAddr"));if(!gip)throw std::runtime_error("Vulkan loader");
  VkApplicationInfo a{VK_STRUCTURE_TYPE_APPLICATION_INFO};a.pApplicationName="Lumen Vulkan Resource Lab";a.apiVersion=VK_API_VERSION_1_0;
  VkInstanceCreateInfo c{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};c.pApplicationInfo=&a;ck(fn<PFN_vkCreateInstance>("vkCreateInstance")(&c,nullptr,&instance),"create instance");
  di=fn<PFN_vkDestroyInstance>("vkDestroyInstance");auto en=fn<PFN_vkEnumeratePhysicalDevices>("vkEnumeratePhysicalDevices");uint32_t n=0;ck(en(instance,&n,nullptr),"enumerate GPUs");if(!n)throw std::runtime_error("No Vulkan GPU");std::vector<VkPhysicalDevice> dev(n);ck(en(instance,&n,dev.data()),"enumerate GPUs");
  auto fam=fn<PFN_vkGetPhysicalDeviceQueueFamilyProperties>("vkGetPhysicalDeviceQueueFamilyProperties");
  for(auto x:dev){uint32_t k=0;fam(x,&k,nullptr);std::vector<VkQueueFamilyProperties> q(k);fam(x,&k,q.data());for(uint32_t i=0;i<k;++i)if(q[i].queueCount&&(q[i].queueFlags&VK_QUEUE_GRAPHICS_BIT)){physical=x;family=i;break;}if(physical)break;}
  if(!physical)throw std::runtime_error("No Vulkan graphics queue");float priority=1;VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};qi.queueFamilyIndex=family;qi.queueCount=1;qi.pQueuePriorities=&priority;
  VkDeviceCreateInfo dc{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};dc.queueCreateInfoCount=1;dc.pQueueCreateInfos=&qi;ck(fn<PFN_vkCreateDevice>("vkCreateDevice")(physical,&dc,nullptr,&device),"create device");gdp=fn<PFN_vkGetDeviceProcAddr>("vkGetDeviceProcAddr");dd=df<PFN_vkDestroyDevice>("vkDestroyDevice");df<PFN_vkGetDeviceQueue>("vkGetDeviceQueue")(device,family,0,&queue);
 }
 struct B{VkBuffer b=VK_NULL_HANDLE;VkDeviceMemory m=VK_NULL_HANDLE;};
 B make(VkDeviceSize size,VkBufferUsageFlags usage,VkMemoryPropertyFlags flags){
  B b;VkBufferCreateInfo ci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};ci.size=size;ci.usage=usage;ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;ck(df<PFN_vkCreateBuffer>("vkCreateBuffer")(device,&ci,nullptr,&b.b),"create buffer");
  VkMemoryRequirements req{};df<PFN_vkGetBufferMemoryRequirements>("vkGetBufferMemoryRequirements")(device,b.b,&req);VkPhysicalDeviceMemoryProperties p{};fn<PFN_vkGetPhysicalDeviceMemoryProperties>("vkGetPhysicalDeviceMemoryProperties")(physical,&p);
  uint32_t index=p.memoryTypeCount;for(uint32_t i=0;i<p.memoryTypeCount;++i)if((req.memoryTypeBits&(1u<<i))&&(p.memoryTypes[i].propertyFlags&flags)==flags){index=i;break;}
  if(index==p.memoryTypeCount){df<PFN_vkDestroyBuffer>("vkDestroyBuffer")(device,b.b,nullptr);throw std::runtime_error("No matching Vulkan memory");}
  VkMemoryAllocateInfo a{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};a.allocationSize=req.size;a.memoryTypeIndex=index;ck(df<PFN_vkAllocateMemory>("vkAllocateMemory")(device,&a,nullptr,&b.m),"allocate");ck(df<PFN_vkBindBufferMemory>("vkBindBufferMemory")(device,b.b,b.m,0),"bind");return b;
 }
 void destroy(B b){df<PFN_vkDestroyBuffer>("vkDestroyBuffer")(device,b.b,nullptr);df<PFN_vkFreeMemory>("vkFreeMemory")(device,b.m,nullptr);}
 void observe(void* data,size_t size,VkBufferUsageFlags usage){
  // Buffer copy sizes are 4-byte aligned. Pad 16-bit index streams if necessary.
  size_t bytes=(size+3)&~size_t(3);auto host=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
  auto up=make(bytes,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,host),gpu=make(bytes,usage|VK_BUFFER_USAGE_TRANSFER_DST_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT),out=make(bytes,VK_BUFFER_USAGE_TRANSFER_DST_BIT,host);
  auto map=df<PFN_vkMapMemory>("vkMapMemory");auto unmap=df<PFN_vkUnmapMemory>("vkUnmapMemory");void* ptr=nullptr;ck(map(device,up.m,0,bytes,0,&ptr),"map");std::memset(ptr,0,bytes);std::memcpy(ptr,data,size);unmap(device,up.m);
  VkCommandPool pool=VK_NULL_HANDLE;VkCommandPoolCreateInfo pc{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};pc.queueFamilyIndex=family;ck(df<PFN_vkCreateCommandPool>("vkCreateCommandPool")(device,&pc,nullptr,&pool),"pool");
  VkCommandBuffer cmd=VK_NULL_HANDLE;VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};ai.commandPool=pool;ai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;ai.commandBufferCount=1;ck(df<PFN_vkAllocateCommandBuffers>("vkAllocateCommandBuffers")(device,&ai,&cmd),"command buffer");
  VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};ck(df<PFN_vkBeginCommandBuffer>("vkBeginCommandBuffer")(cmd,&begin),"begin");VkBufferCopy copy{0,0,bytes};auto cp=df<PFN_vkCmdCopyBuffer>("vkCmdCopyBuffer");cp(cmd,up.b,gpu.b,1,&copy);
  VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};b.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;b.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.buffer=gpu.b;b.size=bytes;
  auto barrier=df<PFN_vkCmdPipelineBarrier>("vkCmdPipelineBarrier");barrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,1,&b,0,nullptr);cp(cmd,gpu.b,out.b,1,&copy);
  b.buffer=out.b;b.dstAccessMask=VK_ACCESS_HOST_READ_BIT;barrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&b,0,nullptr);
  ck(df<PFN_vkEndCommandBuffer>("vkEndCommandBuffer")(cmd),"end");VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};si.commandBufferCount=1;si.pCommandBuffers=&cmd;ck(df<PFN_vkQueueSubmit>("vkQueueSubmit")(queue,1,&si,VK_NULL_HANDLE),"submit");ck(df<PFN_vkQueueWaitIdle>("vkQueueWaitIdle")(queue),"wait");
  ck(map(device,out.m,0,bytes,0,&ptr),"readback");bool same=std::memcmp(data,ptr,size)==0;std::memcpy(data,ptr,size);unmap(device,out.m);df<PFN_vkDestroyCommandPool>("vkDestroyCommandPool")(device,pool,nullptr);destroy(out);destroy(gpu);destroy(up);if(!same)throw std::runtime_error("GPU roundtrip mismatch");
 }
};
LRESULT CALLBACK wnd(HWND h,UINT m,WPARAM w,LPARAM l){if(m==WM_DESTROY){PostQuitMessage(0);return 0;}return DefWindowProcW(h,m,w,l);}
int main(){try{
 Vulkan vk;vk.init();auto storage=std::make_unique<lab::Frame>();auto& frame=*storage;DWORD pid=GetCurrentProcessId();frame.sourcePid=pid;frame.api=lab::vulkan;
 V a{-.5f,-.5f,-.5f},b{.5f,-.5f,-.5f},c{.5f,-.5f,.5f},d{-.5f,-.5f,.5f},e{-.5f,.5f,-.5f},f{.5f,.5f,-.5f},g{.5f,.5f,.5f},h{-.5f,.5f,.5f};std::vector<V> cube;using primitives::quad;quad(cube,a,b,c,d,{});quad(cube,e,f,g,h,{});quad(cube,a,e,h,d,{});quad(cube,b,c,g,f,{});quad(cube,a,b,f,e,{});quad(cube,d,h,g,c,{});
 std::vector<V> meshes[2]={cube,primitives::wedge(true)};
 for(unsigned k=0;k<2;++k){auto& m=frame.meshes[k];for(auto v:meshes[k]){m.vertices[m.count]={v,v.x+.5f,v.z+.5f};m.indices[m.indexCount++]=uint16_t(m.count++);}vk.observe(m.vertices,m.count*sizeof(lab::Vertex),VK_BUFFER_USAGE_VERTEX_BUFFER_BIT);vk.observe(m.indices,m.indexCount*sizeof(uint16_t),VK_BUFFER_USAGE_INDEX_BUFFER_BIT);}
 WNDCLASSW wc{};wc.lpfnWndProc=wnd;wc.hInstance=GetModuleHandleW(nullptr);wc.hCursor=LoadCursor(nullptr,IDC_ARROW);wc.hbrBackground=reinterpret_cast<HBRUSH>(COLOR_WINDOW+1);wc.lpszClassName=L"LumenVulkanResourceLab";RegisterClassW(&wc);
 HWND window=CreateWindowW(wc.lpszClassName,L"Vulkan resource lab | GPU roundtrip passed",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,460,180,nullptr,nullptr,wc.hInstance,nullptr);if(!window)throw std::runtime_error("window");
 CreateWindowW(L"STATIC",L"Vulkan buffers verified.\nLumen renders the scene in DXR.\nNo Vulkan raster output in this test.",WS_CHILD|WS_VISIBLE,20,20,410,90,window,nullptr,wc.hInstance,nullptr);ShowWindow(window,SW_SHOW);
 lab::Channel ch;if(!ch.open(true,pid,L"Frame"))throw std::runtime_error("shared memory");lab::Remote remote;Scene scene=demo();frame.p=scene.p;frame.r=scene.r;frame.u=scene.u;frame.f=scene.f;frame.sun=scene.sun;frame.fov=scene.fov;
 float yaw=0,pitch=-.188f,t=0;bool first=true,paused=false,prev=false;auto last=std::chrono::steady_clock::now();
 for(bool run=true;run;){MSG msg;while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){if(msg.message==WM_QUIT)run=false;TranslateMessage(&msg);DispatchMessageW(&msg);}if(!run)break;
  auto now=std::chrono::steady_clock::now();float dt=std::min(.05f,std::chrono::duration<float>(now-last).count());last=now;int dx=0,dy=0;uint32_t mask=lab::keys(window)|remote.poll(pid,dx,dy);auto key=[&](uint32_t k){return (mask&k)!=0;};bool pause=key(lab::Pause);if(pause&&!prev)paused=!paused;prev=pause;if(!paused)t+=dt;
  yaw+=float(int(key(lab::Right))-int(key(lab::Left)))*dt*1.5f+dx*.0025f;pitch=std::clamp(pitch+float(int(key(lab::Up))-int(key(lab::Down)))*dt*1.5f-dy*.0025f,-1.4f,1.4f);
  frame.f={std::sin(yaw)*std::cos(pitch),std::sin(pitch),-std::cos(yaw)*std::cos(pitch)};frame.r={std::cos(yaw),0,std::sin(yaw)};frame.u=primitives::unit(primitives::cross(frame.r,frame.f));frame.p=primitives::add(frame.p,primitives::mul(primitives::add(primitives::mul(frame.f,float(int(key(lab::W))-int(key(lab::S)))),primitives::mul(frame.r,float(int(key(lab::D))-int(key(lab::A))))),dt*4));
  scene.parts[4].r={std::cos(t),0,-std::sin(t)};scene.parts[4].b={std::sin(t),0,std::cos(t)};frame.partCount=uint32_t(scene.parts.size());for(unsigned i=0;i<frame.partCount;++i){frame.parts[i]=scene.parts[i];frame.parts[i].shape=i==5?4.f:3.f;}
  ++frame.seq;frame.tick=GetTickCount64();if(ch.write(frame,first?sizeof(frame):lab::poseBytes))first=false;std::this_thread::sleep_for(std::chrono::milliseconds(16));
 }return 0;}catch(const std::exception& e){MessageBoxA(nullptr,e.what(),"Vulkan Lab error",MB_OK|MB_ICONERROR);return 1;}}

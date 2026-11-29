#pragma once
#include "protocol.hpp"
#include <type_traits>
namespace lab {
// Fixed schema for the cooperating sample only. Never reads another process's
// memory, loads a DLL into another application, or attaches to a game.
constexpr wchar_t mappingName[]=L"Local\\LumenCaptureLab01.Frame";
constexpr wchar_t mutexName[]=L"Local\\LumenCaptureLab01.Mutex";
constexpr uint32_t magic=0x3143554c; // LUC1
constexpr size_t maxParts=32,maxVertices=96;
struct Mesh {uint32_t count=0;V vertices[maxVertices]{};};
struct Frame {
 uint32_t tag=magic,version=1;
 uint64_t seq=0,tick=0;
 V p{},r{},u{},f{},sun{};
 float fov=55;
 uint32_t partCount=0;
 Part parts[maxParts]{};
 Mesh meshes[2]{};
};
static_assert(std::is_trivially_copyable_v<Frame>);
inline bool vec(V v,float lim){return std::isfinite(v.x)&&std::isfinite(v.y)&&std::isfinite(v.z)&&std::fabs(v.x)<=lim&&std::fabs(v.y)<=lim&&std::fabs(v.z)<=lim;}
inline bool valid(const Frame& a){
 if(a.tag!=magic||a.version!=1||a.seq==0||a.partCount==0||a.partCount>maxParts||!vec(a.p,10000)||!vec(a.r,1.01f)||!vec(a.u,1.01f)||!vec(a.f,1.01f)||!vec(a.sun,1.01f)||!std::isfinite(a.fov)||a.fov<5||a.fov>120)return false;
 for(auto& m:a.meshes){if(m.count<3||m.count>maxVertices||m.count%3)return false;for(uint32_t i=0;i<m.count;++i)if(!vec(m.vertices[i],100))return false;}
 for(uint32_t i=0;i<a.partCount;++i){auto& p=a.parts[i];
  if(p.shape!=3&&p.shape!=4)return false;
  if(!vec(p.p,10000)||!vec(p.r,1.01f)||!vec(p.u,1.01f)||!vec(p.b,1.01f)||!vec(p.s,1000)||p.s.x<=0||p.s.y<=0||p.s.z<=0||!vec(p.c,1)||!vec(p.emissionColor,1))return false;
  if(!std::isfinite(p.metal)||p.metal<0||p.metal>1||!std::isfinite(p.rough)||p.rough<.025f||p.rough>1||!std::isfinite(p.emit)||p.emit<0||p.emit>50)return false;
 }
 return true;
}
inline Scene scene(const Frame& a){if(!valid(a))throw std::runtime_error("invalid lab frame");Scene s;s.seq=a.seq;s.revision=a.seq;s.p=a.p;s.r=a.r;s.u=a.u;s.f=a.f;s.sun=a.sun;s.fov=a.fov;s.parts.assign(a.parts,a.parts+a.partCount);return s;}
}

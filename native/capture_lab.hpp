#pragma once
#include "protocol.hpp"
#include <type_traits>
namespace lab {
// Cooperative sample protocol; no attachment to other processes.
constexpr wchar_t mappingName[]=L"Local\\LumenCaptureLab02.Frame";
constexpr wchar_t mutexName[]=L"Local\\LumenCaptureLab02.Mutex";
constexpr uint32_t magic=0x3343554c;
constexpr uint32_t dx11=11,vulkan=20;constexpr size_t textureSlots=2;
constexpr size_t maxParts=32,maxVertices=128,maxIndices=384,textureSide=256,texturePixels=textureSide*textureSide;
struct Vertex{V p;float u,v;};
static_assert(sizeof(Vertex)==20);
struct Mesh {uint32_t count=0,indexCount=0;Vertex vertices[maxVertices]{};uint16_t indices[maxIndices]{};};
struct Frame {
 uint32_t tag=magic,version=3,sourcePid=0,api=dx11;
 uint64_t seq=0,tick=0;
 V p{},r{},u{},f{},sun{};
 float fov=55;
 uint32_t partCount=0;
 Part parts[maxParts]{};
 Mesh meshes[2]{};
 uint32_t pixels[textureSlots][texturePixels]{};
};
static_assert(std::is_trivially_copyable_v<Frame> && std::is_standard_layout_v<Frame>);
struct Controls{uint64_t tick=0;uint32_t keys=0,viewerPid=0;int64_t mouseX=0,mouseY=0;};
enum Key:uint32_t {W=1,A=2,S=4,D=8,Left=16,Right=32,Up=64,Down=128,Pause=256,Texture=512};
inline bool vec(V v,float lim){return std::isfinite(v.x)&&std::isfinite(v.y)&&std::isfinite(v.z)&&std::fabs(v.x)<=lim&&std::fabs(v.y)<=lim&&std::fabs(v.z)<=lim;}
inline bool validMesh(const Mesh& m){
 if(m.count<3||m.count>maxVertices||m.indexCount<3||m.indexCount>maxIndices||m.indexCount%3)return false;
 for(uint32_t i=0;i<m.count;++i){auto v=m.vertices[i];if(!vec(v.p,100)||!std::isfinite(v.u)||!std::isfinite(v.v)||std::fabs(v.u)>4096||std::fabs(v.v)>4096)return false;}
 for(uint32_t i=0;i<m.indexCount;++i)if(m.indices[i]>=m.count)return false;
 return true;
}
inline MeshData expand(const Mesh& m){
 if(!validMesh(m))throw std::runtime_error("invalid lab mesh");
 MeshData out;out.positions.reserve(m.indexCount);out.uv.reserve(m.indexCount);
 for(uint32_t i=0;i<m.indexCount;++i){auto v=m.vertices[m.indices[i]];out.positions.push_back(v.p);out.uv.push_back({v.u,v.v,0});}
 return out;
}
inline bool valid(const Frame& a){
 if(a.tag!=magic||a.version!=3||!a.sourcePid||(a.api!=dx11&&a.api!=vulkan)||a.seq==0||a.partCount==0||a.partCount>maxParts||!vec(a.p,10000)||!vec(a.r,1.01f)||!vec(a.u,1.01f)||!vec(a.f,1.01f)||!vec(a.sun,1.01f)||!std::isfinite(a.fov)||a.fov<5||a.fov>120)return false;
 for(auto& m:a.meshes)if(!validMesh(m))return false;
 for(uint32_t i=0;i<a.partCount;++i){auto& p=a.parts[i];
  if(p.shape!=3&&p.shape!=4)return false;
  if(!vec(p.p,10000)||!vec(p.r,1.01f)||!vec(p.u,1.01f)||!vec(p.b,1.01f)||!vec(p.s,1000)||p.s.x<=0||p.s.y<=0||p.s.z<=0||!vec(p.c,1)||!vec(p.emissionColor,1))return false;
  if(!std::isfinite(p.metal)||p.metal<0||p.metal>1||!std::isfinite(p.rough)||p.rough<.025f||p.rough>1||!std::isfinite(p.emit)||p.emit<0||p.emit>50||!std::isfinite(p.transmission)||p.transmission<0||p.transmission>1||!std::isfinite(p.ior)||p.ior<1.001f||p.ior>3||!std::isfinite(p.specular)||p.specular<0||p.specular>1)return false;
  if(p.tex[0]!=0&&p.tex[0]!=1&&p.tex[0]!=2)return false;
  for(float x:p.tex)if(!std::isfinite(x))return false;
  if(p.tex[0]>0&&(p.tex[1]!=0||p.tex[2]<=0||p.tex[2]>64||p.tex[3]<=0||p.tex[3]>64||p.tex[4]!=0||p.tex[5]!=0||p.tex[6]!=1||p.tex[7]!=1))return false;
  for(float x:p.extra)if(x!=0)return false;for(float x:p.cloth)if(x!=0)return false;
 }
 return true;
}
inline Scene scene(const Frame& a){if(!valid(a))throw std::runtime_error("invalid lab frame");Scene s;s.seq=a.seq;s.revision=a.seq;s.p=a.p;s.r=a.r;s.u=a.u;s.f=a.f;s.sun=a.sun;s.fov=a.fov;s.parts.assign(a.parts,a.parts+a.partCount);return s;}
}

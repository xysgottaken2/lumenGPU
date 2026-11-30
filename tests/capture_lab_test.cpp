#include "../native/capture_lab.hpp"
#include <cassert>
int main(){
 lab::Frame a;auto d=demo();a.seq=1;a.sourcePid=123;a.p=d.p;a.r=d.r;a.u=d.u;a.f=d.f;a.sun=d.sun;a.partCount=1;a.parts[0]=d.parts[0];a.parts[0].shape=3;
 for(auto& m:a.meshes){m.count=3;m.indexCount=3;m.vertices[0]={{0,0,0},0,0};m.vertices[1]={{1,0,0},1,0};m.vertices[2]={{0,1,0},0,1};m.indices[0]=2;m.indices[1]=0;m.indices[2]=1;}
 assert(lab::valid(a));auto mesh=lab::expand(a.meshes[0]);assert(mesh.positions.size()==3&&mesh.positions[0].y==1&&mesh.uv[0].y==1);
 a.meshes[1].indices[0]=3;assert(!lab::valid(a));a.meshes[1].indices[0]=2;
 a.meshes[1].indexCount=385;assert(!lab::valid(a));a.meshes[1].indexCount=3;
 a.parts[0].shape=99;assert(!lab::valid(a));a.parts[0].shape=3;
 a.parts[0].tex[0]=3;assert(!lab::valid(a));a.parts[0].tex[0]=0;
 assert(lab::scene(a).parts[0].shape==3);
}

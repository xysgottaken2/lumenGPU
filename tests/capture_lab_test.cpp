#include "../native/capture_lab.hpp"
#include <cassert>
int main(){
 lab::Frame a;auto d=demo();a.seq=1;a.p=d.p;a.r=d.r;a.u=d.u;a.f=d.f;a.sun=d.sun;a.partCount=1;a.parts[0]=d.parts[0];a.parts[0].shape=3;
 for(auto& m:a.meshes){m.count=3;m.vertices[0]={0,0,0};m.vertices[1]={1,0,0};m.vertices[2]={0,1,0};}
 assert(lab::valid(a));assert(lab::scene(a).parts[0].shape==3);a.meshes[1].count=97;assert(!lab::valid(a));a.meshes[1].count=3;a.parts[0].shape=99;assert(!lab::valid(a));
}

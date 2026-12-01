package main

import (
 "io"
 "net/http"
 "strconv"
 "slices"
 "bytes"
 "image"
 _ "image/png"
)

// Explicit --vision mode only. Immutable texture slots match the native renderer cache.
func (b *Bridge) visionTextureHandler(w http.ResponseWriter,r *http.Request) {
 if !b.vision || r.Method!="POST" || r.Header.Get("Origin")!="" {
  http.Error(w,"local Vision POST only",403);return
 }
 n,e:=strconv.ParseUint(r.URL.Query().Get("id"),10,32)
 if e!=nil || n<1 || n>textureMax {http.Error(w,"invalid slot",400);return}
 data,e:=io.ReadAll(http.MaxBytesReader(w,r.Body,2<<20))
 if e!=nil {http.Error(w,"texture body too large",413);return}
 cfg,kind,e:=image.DecodeConfig(bytes.NewReader(data))
 if e!=nil||kind!="png"||cfg.Width<1||cfg.Height<1||cfg.Width>512||cfg.Height>512 {
  http.Error(w,"expected PNG up to 512x512",400);return
 }
 id:=uint32(n)
 b.mu.Lock();defer b.mu.Unlock()
 used:=0;for k,p:=range b.textures{if k!=id{used+=len(p)}}
 slots:=len(b.textures);if _,ok:=b.textures[id];ok{slots--}
 pixels,e:=decodeTextureBudget(data,used,slots)
 if e!=nil {http.Error(w,"invalid texture",400);return}
 if old,ok:=b.textures[id];ok {
  if !slices.Equal(old,pixels){http.Error(w,"immutable texture collision; restart bridge and renderer",409);return}
  w.WriteHeader(204);return
 }
 if used+len(pixels)>texturePixelBudget {http.Error(w,"texture budget full",413);return}
 if b.textures==nil {b.textures=make(map[uint32][]uint32)}
 b.textures[id]=pixels;w.WriteHeader(204)
}

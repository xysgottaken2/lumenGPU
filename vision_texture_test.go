package main

import (
 "bytes"
 "image"
 "image/color"
 "image/png"
 "net/http"
 "net/http/httptest"
 "testing"
)

func visionPNG(t *testing.T,c color.RGBA) []byte {
 t.Helper()
 m:=image.NewRGBA(image.Rect(0,0,4,4))
 for y:=0;y<4;y++{for x:=0;x<4;x++{m.SetRGBA(x,y,c)}}
 var b bytes.Buffer
 if err:=png.Encode(&b,m);err!=nil{t.Fatal(err)}
 return b.Bytes()
}
func TestVisionTexture(t *testing.T) {
 b:= &Bridge{vision:true}
 h:=b.handler()
 a:=visionPNG(t,color.RGBA{255,0,0,255})
 z:=visionPNG(t,color.RGBA{0,0,255,255})
 post:=func(data []byte,origin string)int{
  r:=httptest.NewRequest("POST","http://127.0.0.1:8765/api/vision/texture?id=1",bytes.NewReader(data))
  if origin!=""{r.Header.Set("Origin",origin)}
  w:=httptest.NewRecorder();h.ServeHTTP(w,r);return w.Code
 }
 if n:=post(a,"");n!=http.StatusNoContent{t.Fatalf("upload %d",n)}
 if n:=post(a,"");n!=http.StatusNoContent{t.Fatalf("retry %d",n)}
 if n:=post(z,"");n!=http.StatusConflict{t.Fatalf("collision %d",n)}
 if n:=post(a,"https://example.com");n!=http.StatusForbidden{t.Fatalf("origin %d",n)}
 r:=httptest.NewRequest("GET","http://127.0.0.1:8765/api/texture?id=1",nil)
 w:=httptest.NewRecorder();h.ServeHTTP(w,r)
 if w.Code!=200||string(w.Body.Bytes()[:4])!="LGT1"{t.Fatal("native texture not available")}
 normal:=(&Bridge{}).handler()
 r=httptest.NewRequest("POST","http://127.0.0.1:8765/api/vision/texture?id=1",bytes.NewReader(a))
 w=httptest.NewRecorder();normal.ServeHTTP(w,r)
 if w.Code!=404{t.Fatalf("default bridge exposed endpoint: %d",w.Code)}
}

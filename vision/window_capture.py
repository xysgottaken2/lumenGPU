"""Foreground-window capture, using only ordinary desktop pixels and public window APIs."""
import ctypes as C
from ctypes import wintypes as W
import time
import numpy as np

class WindowCapture:
    def __init__(self,title="Roblox"):
        import mss
        self.u=C.WinDLL("user32",use_last_error=True)
        self.u.GetForegroundWindow.restype=W.HWND
        self.u.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int]
        self.u.GetClientRect.argtypes=[W.HWND,C.POINTER(W.RECT)]
        self.u.ClientToScreen.argtypes=[W.HWND,C.POINTER(W.POINT)]
        self.u.GetAsyncKeyState.argtypes=[C.c_int]
        self.u.GetAsyncKeyState.restype=C.c_short
        self.u.IsIconic.argtypes=[W.HWND]
        try:
            self.u.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        except AttributeError:
            try:self.u.SetProcessDPIAware()
            except AttributeError:pass
        self.title=title.casefold()
        self.sct=mss.mss()
        self.held={}
        self.hwnd=None
    def key(self,k):
        down=bool(self.u.GetAsyncKeyState(k)&0x8000)
        edge=down and not self.held.get(k,False)
        self.held[k]=down
        return edge
    def read(self):
        h=self.u.GetForegroundWindow()
        if not h or self.u.IsIconic(h):return None
        buf=C.create_unicode_buffer(512)
        self.u.GetWindowTextW(h,buf,len(buf))
        if buf.value.strip().casefold()!=self.title:return None
        rect=W.RECT();origin=W.POINT(0,0)
        if not self.u.GetClientRect(h,C.byref(rect)) or not self.u.ClientToScreen(h,C.byref(origin)):return None
        w=rect.right-rect.left;hh=rect.bottom-rect.top
        if w<160 or hh<100:return None
        bounds=self.sct.monitors[0]
        if (origin.x<bounds["left"] or origin.y<bounds["top"] or
            origin.x+w>bounds["left"]+bounds["width"] or origin.y+hh>bounds["top"]+bounds["height"]):
            return None
        img=np.array(self.sct.grab(dict(left=origin.x,top=origin.y,width=w,height=hh)))[:,:,:3].copy()
        if self.u.GetForegroundWindow()!=h:return None
        self.hwnd=h
        if img.std()<2:return None
        return img
    def close(self):
        self.sct.close()

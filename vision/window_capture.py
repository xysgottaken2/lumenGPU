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

    def hotkeys_allowed(self):
        return self.hwnd is not None and self.u.GetForegroundWindow()==self.hwnd

class GraphicsCapture(WindowCapture):
    """OS Windows Graphics Capture bound to an explicitly focused HWND, not monitor capture."""
    def __init__(self,title="Roblox"):
        super().__init__(title)
        import threading
        from windows_capture import WindowsCapture
        self.factory=WindowsCapture
        self.lock=threading.Lock()
        self.latest=None;self.control=None;self.closed=False
        self.last_frame=0.;self.last_attempt=0.;self.capture_session=None
    def start_target(self):
        h=self.u.GetForegroundWindow()
        if not h or self.u.IsIconic(h):return
        buf=C.create_unicode_buffer(512)
        self.u.GetWindowTextW(h,buf,len(buf))
        if buf.value.strip().casefold()!=self.title:return
        self.hwnd=h
        self.closed=False
        self.capture_session=self.factory(window_hwnd=int(h),cursor_capture=False)
        cap=self.capture_session
        @cap.event
        def on_frame_arrived(frame, capture_control):
            now=time.monotonic()
            if now-self.last_frame<.025:return
            # Copy the native mapped buffer before returning from callback.
            img=frame.frame_buffer[:,:,:3].copy()
            with self.lock:
                self.latest=img;self.last_frame=now
        @cap.event
        def on_closed():
            self.closed=True
        self.control=cap.start_free_threaded()
        print("Windows Graphics Capture attached to selected game window.",flush=True)
    def read(self):
        now=time.monotonic()
        if self.control is not None and (self.closed or self.control.is_finished()):
            self.control=None;self.hwnd=None
            with self.lock:self.latest=None;self.last_frame=0.
        if self.control is None:
            if now-self.last_attempt>.5:
                self.last_attempt=now
                self.start_target()
            return None
        if self.u.IsIconic(self.hwnd):return None
        with self.lock:
            img=self.latest;age=now-self.last_frame
        if img is None or age>1.5:return None
        # WGC may include window chrome; trim only when client bounds can be mapped safely.
        try:
            rect=W.RECT();origin=W.POINT(0,0);outer=W.RECT()
            dwm=C.WinDLL("dwmapi")
            if (self.u.GetClientRect(self.hwnd,C.byref(rect)) and
                self.u.ClientToScreen(self.hwnd,C.byref(origin)) and
                dwm.DwmGetWindowAttribute(W.HWND(self.hwnd),9,C.byref(outer),C.sizeof(outer))==0):
                h,w=img.shape[:2]
                if abs(w-(outer.right-outer.left))<=2 and abs(h-(outer.bottom-outer.top))<=2:
                    x=origin.x-outer.left;y=origin.y-outer.top
                    cw=rect.right-rect.left;ch=rect.bottom-rect.top
                    if x>=0 and y>=0 and x+cw<=w and y+ch<=h:
                        img=img[y:y+ch,x:x+cw]
        except (OSError,ValueError):pass
        # Cheap sample rather than whole-image statistics on every tracking tick.
        if img[::16,::16].std()<2:return None
        return img
    def close(self):
        if self.control is not None:
            try:self.control.stop()
            except Exception:pass
        super().close()

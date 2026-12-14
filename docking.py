"""Top-edge docking in Qt logical coordinates. Native inspection is read-only."""
import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Rect:
    x:int
    y:int
    w:int
    h:int
    @property
    def right(self):return self.x+self.w
    @property
    def bottom(self):return self.y+self.h

def free_position(area, width, height, occupied, gap=6, preferred=None):
    """Prefer a neighbor's right edge, then left, then the nearest free slot."""
    if width>area.w or height>area.h:return None
    center=area.x+(area.w-width)//2
    ideal=center if preferred is None else min(max(preferred,area.x),area.right-width)
    obstacles=[r for r in occupied if r.w>0 and r.h>0 and r.x<area.right and r.right>area.x and r.y<area.bottom and r.bottom>area.y]
    # Try the top edge first, then the smallest possible vertical offset.
    ys=sorted({area.y}|{max(area.y,r.bottom+gap) for r in obstacles})
    for y in ys:
        if y+height>area.bottom:continue
        row=[r for r in obstacles if r.y<y+height+gap and r.bottom+gap>y]
        def fits(x):
            return area.x<=x<=area.right-width and all(x+width+gap<=r.x or x>=r.right+gap for r in row)
        if not row:return ideal,y
        # Treat the closest existing dock to the preferred position as the anchor.
        anchor=min(row,key=lambda r:abs((r.x+r.right)/2-(ideal+width/2)))
        for x in (anchor.right+gap,anchor.x-gap-width):
            if fits(x):return x,y
        candidates={ideal,area.x,area.right-width}
        for r in row:candidates.update((r.right+gap,r.x-gap-width))
        good=[x for x in candidates if fits(x)]
        if good:return min(good,key=lambda x:(abs(x-ideal),x)),y
    return None

def native_docks(hwnd, geometry, available):
    """Visible topmost/tool windows and thin top-edge windows on the current screen.

    Win32 rectangles use native screen coordinates; map relative to the native
    monitor origin into the corresponding Qt logical screen to support scaling.
    Never change another window or inspect its contents.
    """
    if os.name!="nt":return []
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL("user32",use_last_error=True)
    class MONITORINFO(c.Structure):
        _fields_=[("cbSize",w.DWORD),("rcMonitor",w.RECT),("rcWork",w.RECT),("dwFlags",w.DWORD)]
    u.MonitorFromWindow.argtypes=[w.HWND,w.DWORD];u.MonitorFromWindow.restype=w.HANDLE
    u.GetMonitorInfoW.argtypes=[w.HANDLE,c.POINTER(MONITORINFO)];u.GetMonitorInfoW.restype=w.BOOL
    u.GetWindowRect.argtypes=[w.HWND,c.POINTER(w.RECT)];u.GetWindowRect.restype=w.BOOL
    u.GetWindowThreadProcessId.argtypes=[w.HWND,c.POINTER(w.DWORD)];u.GetWindowThreadProcessId.restype=w.DWORD
    u.GetWindowLongW.argtypes=[w.HWND,c.c_int];u.GetWindowLongW.restype=c.c_long
    for name in ("IsWindowVisible","IsIconic","IsZoomed"):
        fn=getattr(u,name);fn.argtypes=[w.HWND];fn.restype=w.BOOL
    monitor=u.MonitorFromWindow(hwnd,2)
    info=MONITORINFO();info.cbSize=c.sizeof(info)
    if not monitor or not u.GetMonitorInfoW(monitor,c.byref(info)):return []
    nr=info.rcMonitor
    sx=geometry.w/max(1,nr.right-nr.left);sy=geometry.h/max(1,nr.bottom-nr.top)
    try:
        dwm=c.WinDLL("dwmapi")
        cloak=dwm.DwmGetWindowAttribute
        cloak.argtypes=[w.HWND,w.DWORD,c.c_void_p,w.DWORD];cloak.restype=c.c_long
    except (OSError,AttributeError):cloak=None
    own=os.getpid();out=[]
    CALLBACK=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    @CALLBACK
    def visit(handle,_):
        try:
            if not u.IsWindowVisible(handle) or u.IsIconic(handle) or u.IsZoomed(handle):return True
            pid=w.DWORD();u.GetWindowThreadProcessId(handle,c.byref(pid))
            if pid.value==own or u.MonitorFromWindow(handle,2)!=monitor:return True
            if cloak is not None:
                hidden=w.DWORD()
                if cloak(handle,14,c.byref(hidden),c.sizeof(hidden))==0 and hidden.value:return True
            r=w.RECT()
            if not u.GetWindowRect(handle,c.byref(r)):return True
            x=geometry.x+round((r.left-nr.left)*sx);y=geometry.y+round((r.top-nr.top)*sy)
            right=geometry.x+round((r.right-nr.left)*sx);bottom=geometry.y+round((r.bottom-nr.top)*sy)
            rect=Rect(x,y,right-x,bottom-y)
            if rect.w<=0 or rect.h<=0 or rect.y>available.y+40 or rect.bottom<=available.y:return True
            if rect.right<=available.x or rect.x>=available.right:return True
            # Ordinary maximized/full-screen apps are not desktop docks.
            if rect.h>=available.h*.85:return True
            ex=u.GetWindowLongW(handle,-20)
            if ex & (0x8|0x80) or rect.h<=100:out.append(rect)
        except Exception:pass
        return True
    u.EnumWindows.argtypes=[CALLBACK,w.LPARAM];u.EnumWindows.restype=w.BOOL
    u.EnumWindows(visit,0)
    return out

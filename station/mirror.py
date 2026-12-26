"""Windows Desktop Window Manager thumbnails. No recording or window activation."""

import ctypes as c
import os
import sys
from ctypes import wintypes as w

ALLOWED = {"Bambu Lab": "bambu-studio.exe", "Anycubic": "anycubicslicernext.exe"}
WINDOWS = sys.platform == "win32"
VIDEO_PANEL = "Camera Full Screen"


class Props(c.Structure):
    _fields_ = [
        ("flags", w.DWORD),
        ("dest", w.RECT),
        ("src", w.RECT),
        ("opacity", w.BYTE),
        ("visible", w.BOOL),
        ("client", w.BOOL),
    ]


if WINDOWS:
    user = c.WinDLL("user32")
    kernel = c.WinDLL("kernel32")
    dwm = c.WinDLL("dwmapi")
    CALLBACK = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    def sig(api, name, result, *args):
        f = getattr(api, name)
        f.restype = result
        f.argtypes = args

    sig(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    sig(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    sig(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    sig(user, "EnumWindows", w.BOOL, CALLBACK, w.LPARAM)
    sig(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    sig(user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    sig(user, "IsWindowVisible", w.BOOL, w.HWND)
    sig(user, "IsIconic", w.BOOL, w.HWND)
    sig(dwm, "DwmRegisterThumbnail", c.c_long, w.HWND, w.HWND, c.POINTER(w.HANDLE))
    sig(dwm, "DwmUnregisterThumbnail", c.c_long, w.HANDLE)
    sig(dwm, "DwmQueryThumbnailSourceSize", c.c_long, w.HANDLE, c.POINTER(w.SIZE))
    sig(dwm, "DwmUpdateThumbnailProperties", c.c_long, w.HANDLE, c.POINTER(Props))


def windows(brand):
    found = {}
    if not WINDOWS or brand not in ALLOWED:
        return found

    @CALLBACK
    def visit(handle, param):
        if not user.IsWindowVisible(handle):
            return True
        title = c.create_unicode_buffer(512)
        if not user.GetWindowTextW(handle, title, 512):
            return True
        pid = w.DWORD()
        user.GetWindowThreadProcessId(handle, c.byref(pid))
        process = kernel.OpenProcess(0x1000, False, pid)
        if process:
            try:
                path = c.create_unicode_buffer(1024)
                size = w.DWORD(1024)
                if (
                    kernel.QueryFullProcessImageNameW(process, 0, path, c.byref(size))
                    and os.path.basename(path.value).casefold() == ALLOWED[brand]
                ):
                    found[title.value] = None if title.value in found else handle
            finally:
                kernel.CloseHandle(process)
        return True

    user.EnumWindows(visit, 0)
    return found


def process_id(handle):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(handle, c.byref(pid))
    return pid.value


def video_window(brand, main, choices):
    """Studio can render its video in a separate full-screen window.

    Only pair it with the sole selected Studio window in that same process.
    Never substitute a window from a different slicer instance.
    """
    if brand != "Bambu Lab" or not main or not WINDOWS:
        return None
    video = choices.get(VIDEO_PANEL)
    if not video or video == main or user.IsIconic(video):
        return None
    pid = process_id(main)
    if not pid or pid != process_id(video):
        return None
    if any(h and h not in (main, video) and process_id(h) == pid for h in choices.values()):
        return None
    return video


def fit(rect, src):
    x, y, a, b = rect
    _sx, _sy, sw, sh = src
    scale = min(a / sw, b / sh)
    width, height = sw * scale, sh * scale
    x += 0.5 * (a - width)
    y += 0.5 * (b - height)
    return w.RECT(round(x), round(y), round(x + width), round(y + height))


def defaults(brand):
    """Measured from the standard wide Workbench and Device layouts."""
    if brand == "Anycubic":
        width, height = 1707, 912
        clips = [(276, 446, 555, 414), (866, 169, 240, 67)]
    else:
        width, height = 1689, 900
        clips = [(237, 116, 824, 465), (375, 715, 558, 82)]
    return [
        tuple(
            round(v * 10000 / length)
            for v, length in zip(clip, (width, height, width, height), strict=True)
        )
        for clip in clips
    ]


def pixels(size, area):
    x, y, a, b = area
    left = min(size.cx - 1, round(size.cx * x / 10000))
    top = min(size.cy - 1, round(size.cy * y / 10000))
    return (
        left,
        top,
        max(1, round(size.cx * (x + a) / 10000) - left),
        max(1, round(size.cy * (y + b) / 10000) - top),
    )


def show_region(handle, rect, size, area, opacity=255):
    clip = pixels(size, area)
    x, y, a, b = clip
    props = Props(31, fit(rect, clip), w.RECT(x, y, x + a, y + b), opacity, 1, 0)
    return dwm.DwmUpdateThumbnailProperties(handle, c.byref(props)) == 0


class Mirror:
    def __init__(self):
        self.handles = []
        self.hwnd = None

    def close(self):
        for h in self.handles:
            dwm.DwmUnregisterThumbnail(h)
        self.handles = []
        self.hwnd = None

    def attach(self, sources, dest):
        if self.hwnd != (dest, sources):
            self.close()
            for window in sources:
                thumbnail = w.HANDLE()
                if dwm.DwmRegisterThumbnail(dest, window, c.byref(thumbnail)):
                    self.close()
                    return False
                self.handles.append(thumbnail)
            self.hwnd = (dest, sources)
        return True

    def size(self, index):
        size = w.SIZE()
        if dwm.DwmQueryThumbnailSourceSize(self.handles[index], c.byref(size)) or min(size.cx, size.cy) < 1:
            return None
        return size

    def update(self, source, dest, brand, regions, video=None, areas=((), ())):
        if not WINDOWS or not source or user.IsIconic(source):
            self.close()
            tab = "Workbench" if brand == "Anycubic" else "Device"
            return f"Open the saved slicer window on its {tab} tab."
        sources = (video or source, source)
        if not self.attach(sources, dest):
            return "Cannot mirror the selected window."
        clips = defaults(brand)
        for i, (h, rect) in enumerate(zip(self.handles, regions, strict=True)):
            size = self.size(i)
            if not size:
                self.close()
                return "Waiting for the slicer."
            area = areas[i] or clips[i]
            if video and i == 0:
                area = (0, 0, 10000, 10000)
            elif not areas[i] and abs(size.cx / size.cy / 1.875 - 1) > 0.075:
                self.close()
                return "Adjust both slicer areas in settings."
            if not show_region(h, rect, size, area):
                self.close()
                return "Waiting for the slicer."
        return ""

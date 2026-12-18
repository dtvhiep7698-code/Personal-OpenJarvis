"""Floating Jarvis orb: a small always-on-top, transparent animated sphere in the
corner of the screen while the HUD window is minimised.

  * click        -> bring the Jarvis HUD back
  * drag         -> move the orb
  * right-click  -> hide the orb

Started by the HUD server; reads /api/state to follow the HUD (thinking,
speaking) and to know when to hide. Pure Win32 (ctypes) + Pillow, so it needs no
extra packages. The window is a per-pixel-alpha layered window, so the glow
blends smoothly into whatever is behind it.
"""
from __future__ import annotations

import ctypes
import json
import math
import subprocess
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

URL = "http://127.0.0.1:8765"
LAUNCHER = Path.home() / "OpenJarvis" / "start-jarvis.ps1"

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x8, 0x80, 0x08000000
WM_DESTROY, WM_TIMER, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE, WM_RBUTTONUP = 0x2, 0x113, 0x201, 0x202, 0x200, 0x205
SW_HIDE, SW_SHOWNOACTIVATE, SW_RESTORE = 0, 4, 9
ULW_ALPHA, AC_SRC_ALPHA = 2, 1
HWND_TOPMOST = -1

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
                ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]


for fn, args in {
    "CreateWindowExW": [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                        ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID],
    "UpdateLayeredWindow": [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
                            wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                            ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD],
    "SetWindowPos": [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT],
}.items():
    getattr(user32, fn).argtypes = args
user32.CreateWindowExW.restype = wintypes.HWND
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.CreateCompatibleDC.restype = wintypes.HDC
user32.GetDC.restype = wintypes.HDC

DPI = user32.GetDpiForSystem() if hasattr(user32, "GetDpiForSystem") else 96
S = int(150 * DPI / 96)          # window size (px)
SS = 2                           # supersampling for smooth lines

# ------------------------------------------------------------------ drawing
_rng = np.random.default_rng(7)
RINGS = [dict(r=0.20 + i * 0.075, w=2.6 if i % 3 == 0 else 1.3, speed=(1 if i % 2 else -1) * (0.25 + _rng.random() * 0.6),
              segs=[(_rng.random() * 360, 25 + _rng.random() * 110) for _ in range(2 + i % 3)],
              a=0.35 + _rng.random() * 0.45) for i in range(8)]
DUST = [(_rng.random() * 6.283, 0.15 + _rng.random() * 0.7, (_rng.random() - 0.5) * 0.03) for _ in range(40)]


def _glow_layer(size: int) -> np.ndarray:
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    d = np.hypot(x - size / 2, y - size / 2) / (size / 2)
    return np.clip(1 - d, 0, 1)


GLOW = _glow_layer(S)


def render(t: float, mode: str, level: float) -> bytes:
    big = S * SS
    c, R = big / 2, big / 2 * 0.70
    spin = {"think": 3.5, "speak": 1.8, "listen": 1.8}.get(mode, 1.0)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    gold = lambda a: (255, 210, 130, int(255 * max(0, min(1, a))))
    # sphere outline, meridians and parallels
    d.ellipse([c - R, c - R, c + R, c + R], outline=gold(0.75), width=2 * SS)
    for k in range(6):
        rx = abs(math.cos(t * 0.25 * spin + k * 0.52)) * R
        d.ellipse([c - rx, c - R, c + rx, c + R], outline=gold(0.22), width=SS)
    for k in range(-3, 4):
        yy = k * R * 0.25
        rx = math.sqrt(max(0, R * R - yy * yy))
        d.ellipse([c - rx, c + yy - rx * 0.1, c + rx, c + yy + rx * 0.1], outline=gold(0.18), width=SS)
    # tilted orbit
    d.ellipse([c - R * 1.32, c - R * 0.26, c + R * 1.32, c + R * 0.26], outline=gold(0.85), width=2 * SS)
    # rotating ring segments
    for rg in RINGS:
        rr = R * rg["r"] * 1.15
        for st, ln in rg["segs"]:
            a0 = st + t * 40 * rg["speed"] * spin
            d.arc([c - rr, c - rr, c + rr, c + rr], a0, a0 + ln, fill=gold(rg["a"] + level * 0.3), width=int(rg["w"] * SS))
    # tick ring
    for k in range(72):
        a = k / 72 * 6.283 + t * 0.05
        r1, r2 = R * 1.12, R * (1.07 if k % 6 else 1.02)
        d.line([c + math.cos(a) * r1, c + math.sin(a) * r1, c + math.cos(a) * r2, c + math.sin(a) * r2],
               fill=gold(0.45), width=SS)
    for a0, r0, sp in DUST:
        a = a0 + t * sp * 20 * spin
        x, y = c + math.cos(a) * r0 * R, c + math.sin(a) * r0 * R * 0.9
        d.ellipse([x - SS, y - SS, x + SS, y + SS], fill=gold(0.7))
    img = img.resize((S, S), Image.LANCZOS)
    lines = np.asarray(img, dtype=np.float32) / 255.0
    # glowing core + soft halo (additive), alpha from intensity
    pulse = 0.85 + level * 0.8 + (0.25 * math.sin(t * 6) if mode == "think" else 0.08 * math.sin(t * 1.5))
    core = np.clip(GLOW ** 7 * 1.5 * pulse, 0, 1)
    halo = np.clip(GLOW ** 2.2 * 0.55 * pulse, 0, 1)
    blur = np.asarray(img.resize((S // 4, S // 4), Image.BILINEAR).resize((S, S), Image.BILINEAR), dtype=np.float32)[..., 3] / 255.0
    col = np.array([1.0, 0.78, 0.42], dtype=np.float32)
    rgb = (lines[..., :3] * lines[..., 3:4]
           + halo[..., None] * col + core[..., None] * np.array([1.0, 0.94, 0.80], dtype=np.float32)
           + blur[..., None] * col * 0.6)
    alpha = np.clip(lines[..., 3] + halo * 0.9 + core + blur * 0.6, 0, 1)
    rgb = np.clip(rgb, 0, 1)
    rgb = np.minimum(rgb, alpha[..., None])            # premultiplied
    bgra = np.dstack([rgb[..., 2], rgb[..., 1], rgb[..., 0], alpha])
    return (bgra * 255).astype(np.uint8).tobytes()


# ------------------------------------------------------------------ window
state = {"mode": "idle", "orb": True, "level": 0.0, "alive": time.time()}


def poll() -> None:
    while True:
        try:
            with urllib.request.urlopen(URL + "/api/state", timeout=2) as r:
                st = json.loads(r.read())
            state.update(mode=st.get("mode", "idle"), orb=st.get("orb", True), alive=time.time())
        except Exception:
            pass
        time.sleep(0.25)


def post_state(**kw) -> None:
    try:
        req = urllib.request.Request(URL + "/api/state", data=json.dumps(kw).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2).close()
    except Exception:
        pass


def restore_hud() -> None:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if buf.value.startswith("J.A.R.V.I.S"):
            found.append(hwnd)
        return True

    user32.EnumWindows(enum, 0)
    if found:
        user32.ShowWindow(found[0], SW_RESTORE)
        user32.SetForegroundWindow(found[0])
    else:
        subprocess.Popen(["powershell", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
                          "-File", str(LAUNCHER), "ui"], creationflags=0x08000000)
    state["orb"] = False
    post_state(orb=False)


class Orb:
    def __init__(self) -> None:
        self.hinst = kernel32.GetModuleHandleW(None)
        self.proc = WNDPROC(self.wndproc)
        wc = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=self.proc, hInstance=self.hinst,
                         hCursor=user32.LoadCursorW(None, 32649), lpszClassName="JarvisOrb")
        user32.RegisterClassExW(ctypes.byref(wc))
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
        self.x, self.y = work.right - S - 12, work.bottom - S - 12
        self.hwnd = user32.CreateWindowExW(WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                           "JarvisOrb", "Jarvis Orb", WS_POPUP, self.x, self.y, S, S,
                                           None, None, self.hinst, None)
        self.screen = user32.GetDC(None)
        self.mem = gdi32.CreateCompatibleDC(self.screen)
        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=S, biHeight=-S, biPlanes=1, biBitCount=32)
        self.bits = ctypes.c_void_p()
        self.dib = gdi32.CreateDIBSection(self.mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        gdi32.SelectObject(self.mem, self.dib)
        self.drag = None
        self.visible = False
        self.t0 = time.time()
        user32.SetTimer(self.hwnd, 1, 55, None)

    def frame(self) -> None:
        if time.time() - state["alive"] > 15:      # HUD server gone: quit
            user32.PostQuitMessage(0)
            return
        want = bool(state["orb"])
        if want != self.visible:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if want else SW_HIDE)
            if want:
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            self.visible = want
        if not want:
            return
        t = time.time() - self.t0
        mode = state["mode"]
        self.tick = getattr(self, "tick", 0) + 1
        if mode == "idle" and self.tick % 2:  # idle: ~9 fps is plenty, halves CPU
            return
        target = 0.5 + 0.4 * math.sin(t * 9) if mode == "speak" else (0.3 if mode == "listen" else 0.0)
        state["level"] += (target - state["level"]) * 0.2
        data = render(t, mode, max(0.0, state["level"]))
        ctypes.memmove(self.bits, data, len(data))
        pt, size, src = wintypes.POINT(self.x, self.y), wintypes.SIZE(S, S), wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(self.hwnd, self.screen, ctypes.byref(pt), ctypes.byref(size), self.mem,
                                   ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA)

    def wndproc(self, hwnd, msg, wp, lp):
        if msg == WM_TIMER:
            self.frame()
            return 0
        if msg == WM_LBUTTONDOWN:
            p = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(p))
            self.drag = (p.x, p.y, self.x, self.y, False)
            user32.SetCapture(hwnd)
            return 0
        if msg == WM_MOUSEMOVE and self.drag:
            p = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(p))
            sx, sy, ox, oy, moved = self.drag
            if moved or abs(p.x - sx) + abs(p.y - sy) > 4:
                self.x, self.y = ox + p.x - sx, oy + p.y - sy
                self.drag = (sx, sy, ox, oy, True)
            return 0
        if msg == WM_LBUTTONUP and self.drag:
            moved = self.drag[4]
            self.drag = None
            user32.ReleaseCapture()
            if not moved:
                restore_hud()
            return 0
        if msg == WM_RBUTTONUP:
            state["orb"] = False
            post_state(orb=False)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)


def main() -> None:
    # only one orb at a time
    kernel32.CreateMutexW(None, False, "JarvisOrbSingleton")
    if kernel32.GetLastError() == 183:
        return
    threading.Thread(target=poll, daemon=True).start()
    orb = Orb()
    msg = MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()

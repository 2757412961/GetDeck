import ctypes
import os
from ctypes import wintypes


def api():
    if os.name != "nt":
        raise RuntimeError("Live window capture/control currently requires Windows")
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    return user


def list_windows():
    user = api()
    result = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(hwnd, _):
        if user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(user.GetWindowTextLengthW(hwnd) + 1)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value:
                result.append({"hwnd": int(hwnd), "title": title.value})
        return True

    user.EnumWindows(visit, 0)
    return result


class GameWindow:
    def __init__(self, title, profile, hwnd=None):
        matches = [w for w in list_windows() if w["hwnd"] == hwnd] if hwnd is not None else [w for w in list_windows() if title.casefold() in w["title"].casefold()]
        if len(matches) != 1:
            raise RuntimeError(f"Window title must uniquely select a window; matched {len(matches)}")
        self.hwnd = matches[0]["hwnd"]
        self.title = matches[0]["title"]
        self.profile = profile
        self.user = api()

    def geometry(self):
        if not self.user.IsWindow(self.hwnd) or self.user.IsIconic(self.hwnd):
            raise RuntimeError("Target window is closed or minimized")
        rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        if not self.user.GetClientRect(self.hwnd, ctypes.byref(rect)) or not self.user.ClientToScreen(self.hwnd, ctypes.byref(origin)):
            raise RuntimeError("Cannot read window client geometry")
        w, h = rect.right, rect.bottom
        if w < 200 or h < 200:
            raise RuntimeError("Window client area is too small")
        l, t, r, b = self.profile["viewport"]
        return (origin.x + round(l * w), origin.y + round(t * h), round(r * w) - round(l * w), round(b * h) - round(t * h))

    def stop_requested(self):
        return bool(self.user.GetAsyncKeyState(0x77) & 0x8000)  # F8

    def guard(self, expected=None):
        check = getattr(self, "check_cancel", None)
        if check:
            check()
        if self.stop_requested():
            raise InterruptedError("F8 stop requested")
        if self.user.GetForegroundWindow() != self.hwnd:
            raise InterruptedError("Target window lost focus; stopped before input")
        geometry = self.geometry()
        if expected is not None and geometry != expected:
            raise InterruptedError("Window moved or resized during action")
        return geometry

    def is_foreground(self):
        return self.user.GetForegroundWindow() == self.hwnd

    def capture(self):
        import mss
        import numpy as np
        x, y, w, h = self.geometry()
        with mss.mss() as screen:
            return np.array(screen.grab({"left": x, "top": y, "width": w, "height": h}))[:, :, :3].copy()

    def click(self, point, expected):
        import pyautogui
        pyautogui.FAILSAFE = True
        x, y, w, h = self.guard(expected)
        px, py = point
        if not (0 <= px < w and 0 <= py < h):
            raise ValueError("Click is outside captured viewport")
        pyautogui.click(x + px, y + py)

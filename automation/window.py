import ctypes
import os
import time
from contextlib import contextmanager
from ctypes import wintypes

from .wgc import WgcCapture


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

    def client_geometry(self):
        if not self.user.IsWindow(self.hwnd) or self.user.IsIconic(self.hwnd):
            raise RuntimeError("Target window is closed or minimized")
        rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        if not self.user.GetClientRect(self.hwnd, ctypes.byref(rect)) or not self.user.ClientToScreen(self.hwnd, ctypes.byref(origin)):
            raise RuntimeError("Cannot read window client geometry")
        w, h = rect.right, rect.bottom
        if w < 200 or h < 200:
            raise RuntimeError("Window client area is too small")
        return origin.x, origin.y, w, h

    def viewport_geometry(self, client):
        x, y, w, h = client
        l, t, r, b = self.profile["viewport"]
        return (x + round(l * w), y + round(t * h), round(r * w) - round(l * w), round(b * h) - round(t * h))

    def geometry(self):
        return self.viewport_geometry(self.client_geometry())

    def frame_geometry(self):
        rect = wintypes.RECT()
        # DWMWA_EXTENDED_FRAME_BOUNDS excludes the invisible resize border.
        get_attribute = ctypes.windll.dwmapi.DwmGetWindowAttribute
        get_attribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        if get_attribute(self.hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            raise RuntimeError("无法获取 WGC 窗口边框范围")
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def stop_requested(self):
        return bool(self.user.GetAsyncKeyState(0x77) & 0x8000)  # F8

    def check_stop(self):
        check = getattr(self, "check_cancel", None)
        if check:
            check()
        if self.stop_requested():
            raise InterruptedError("F8 stop requested")

    def guard(self, expected=None):
        self.check_stop()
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

    @contextmanager
    def wgc(self):
        self.check_stop()
        self.client_geometry()
        with WgcCapture(self.hwnd) as capture:
            def grab():
                client = self.client_geometry()
                bounds = self.frame_geometry()
                image = capture.grab(self.check_stop)
                if client != self.client_geometry() or bounds != self.frame_geometry():
                    raise RuntimeError("WGC 取帧时窗口位置或尺寸变化，请重新获取画面")
                if image.shape[:2] == (client[3], client[2]):
                    source_x, source_y = client[:2]
                elif image.shape[:2] == (bounds[3], bounds[2]):
                    source_x, source_y = bounds[:2]
                else:
                    raise RuntimeError("WGC 帧尺寸与窗口范围不一致，请重新获取或切换到前台兼容（mss）")
                x, y, width, height = self.viewport_geometry(client)
                x, y = x - source_x, y - source_y
                if x < 0 or y < 0 or not width or not height or x + width > image.shape[1] or y + height > image.shape[0]:
                    raise RuntimeError("WGC 帧未覆盖完整游戏区域")
                image = image[y:y + height, x:x + width].copy()
                if not image.any():
                    raise RuntimeError("WGC 返回黑帧，请恢复窗口或切换到前台兼容（mss）")
                return image

            yield grab

    def snapshot(self, backend):
        if backend == "wgc":
            with self.wgc() as grab:
                return grab()
        time.sleep(5)
        self.guard()
        return self.capture()

    def click(self, point, expected):
        import pyautogui
        pyautogui.FAILSAFE = True
        x, y, w, h = self.guard(expected)
        px, py = point
        if not (0 <= px < w and 0 <= py < h):
            raise ValueError("Click is outside captured viewport")
        pyautogui.click(x + px, y + py)

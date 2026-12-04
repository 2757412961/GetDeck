from threading import Condition
from time import monotonic


class WgcFrameTimeout(RuntimeError):
    pass


class WgcCapture:
    """Read a new frame from a single window and own its WGC session."""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.condition = Condition()
        self.requested = True
        self.closed = False
        self.frame = None

    def __enter__(self):
        try:
            from windows_capture import WindowsCapture

            capture = WindowsCapture(window_hwnd=self.hwnd, cursor_capture=False)

            @capture.event
            def on_frame_arrived(frame, _control):
                with self.condition:
                    if self.requested:
                        self.frame = frame.frame_buffer[:, :, :3].copy()
                        self.requested = False
                        self.condition.notify()

            @capture.event
            def on_closed():
                with self.condition:
                    self.closed = True
                    self.condition.notify()

            self.control = capture.start_free_threaded()
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise RuntimeError(f"无法启动 WGC：{error}。可切换到前台兼容（mss）。") from error
        return self

    def __exit__(self, exc_type, exc, traceback):
        if not self.control.is_finished():
            self.control.stop()

    def grab(self, check):
        deadline = monotonic() + 3.0
        with self.condition:
            self.requested = self.frame is None
            try:
                while not self.closed and self.frame is None:
                    check()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise WgcFrameTimeout("WGC 未收到新帧。请确认窗口未最小化，或切换到前台兼容（mss）。")
                    self.condition.wait(min(0.1, remaining))
                check()
                if self.closed:
                    raise RuntimeError("WGC 采集已关闭")
                return self.frame
            finally:
                self.requested = False
                self.frame = None

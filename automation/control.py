"""Thread-safe control shared by the desktop UI and the existing runtime."""
import threading


class SessionCancelled(InterruptedError):
    pass


class SessionControl:
    def __init__(self):
        self.stopped = threading.Event()
        self.paused = threading.Event()
        self._lock = threading.Lock()
        self.action_active = False
        self.reason = "用户停止"

    def stop(self, reason="用户停止"):
        with self._lock:
            self.reason = reason
            self.stopped.set()

    def pause(self):
        with self._lock:
            if self.action_active:
                self.reason = "动作尚未确认时请求暂停，已中止执行；请检查游戏后重新开始"
                self.stopped.set()
                return False
            self.paused.set()
            return True

    def resume(self):
        self.paused.clear()

    def check(self):
        if self.stopped.is_set():
            raise SessionCancelled(self.reason)

    def begin_action(self):
        with self._lock:
            self.check()
            if self.paused.is_set():
                return False
            self.action_active = True
            return True

    def end_action(self):
        with self._lock:
            self.action_active = False

    def sleep(self, seconds):
        self.stopped.wait(seconds)
        self.check()

    def wait_if_paused(self, emit):
        if not self.paused.is_set():
            return False
        emit({"event": "paused", "reason": "已暂停观察与决策"})
        while self.paused.is_set():
            self.sleep(0.1)
        emit({"event": "resumed", "reason": "继续前将重新读取游戏画面"})
        return True

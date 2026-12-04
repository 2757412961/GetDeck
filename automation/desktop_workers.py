import copy

from PySide6.QtCore import QThread, Signal

from .control import SessionControl


class TaskThread(QThread):
    result = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, tag, function, parent=None):
        super().__init__(parent)
        self.tag, self.function = tag, function

    def run(self):
        try:
            value = self.function()
            if not self.isInterruptionRequested():
                self.result.emit(self.tag, value)
        except Exception as error:
            if not self.isInterruptionRequested():
                self.failed.emit(self.tag, str(error))


class SessionThread(QThread):
    frame = Signal(object, object)
    event = Signal(object)
    failed = Signal(str)

    def __init__(self, profile, target, output, execute, parent=None, *, capture_backend="mss"):
        super().__init__(parent)
        self.profile = copy.deepcopy(profile)
        self.target, self.output, self.execute = dict(target), output, execute
        self.capture_backend = capture_backend
        self.control = SessionControl()

    def run(self):
        try:
            from .runtime import run
            run(self.profile, self.target["title"], self.output, self.execute,
                control=self.control, on_frame=self.frame.emit, on_event=self.event.emit,
                target_hwnd=self.target["hwnd"], capture_backend=self.capture_backend)
        except Exception as error:
            if not self.control.stopped.is_set():
                self.failed.emit(str(error))

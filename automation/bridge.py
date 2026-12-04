import json
import os
import queue
import subprocess
import threading
import time

from .config import ROOT


def node_executable():
    bundled = ROOT / "runtime/node.exe"
    return str(bundled) if bundled.is_file() else "node"


class NodeBridge:
    def __init__(self, script, timeout=60):
        self.timeout = timeout
        self.check_cancel = None
        self.process = subprocess.Popen(
            [node_executable(), str(ROOT / script)], cwd=ROOT, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=None, encoding="utf-8", bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.responses = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            self.responses.put(line)
        self.responses.put(None)

    def request(self, value):
        if self.process.poll() is not None:
            raise RuntimeError("Node worker exited")
        self.process.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        deadline = time.monotonic() + self.timeout
        while True:
            if self.check_cancel:
                self.check_cancel()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                raise TimeoutError("Node worker response timed out")
            try:
                line = self.responses.get(timeout=min(0.05, remaining) if self.check_cancel else remaining)
                break
            except queue.Empty:
                continue
        if line is None:
            raise RuntimeError("Node worker closed its output")
        result = json.loads(line)
        if result.get("error"):
            raise RuntimeError(result["error"])
        return result

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

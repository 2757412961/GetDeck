import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from automation.bridge import NodeBridge
from automation.control import SessionCancelled, SessionControl
from automation.session import RunReport


class SessionTests(unittest.TestCase):
    def test_stopping_a_silent_node_releases_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "silent.mjs"
            script.write_text("process.stdin.resume()", encoding="utf-8")
            control = SessionControl()
            with NodeBridge(script, timeout=10) as worker:
                worker.check_cancel = control.check
                timer = threading.Timer(0.15, control.stop)
                started = time.monotonic()
                timer.start()
                try:
                    with self.assertRaises(SessionCancelled):
                        worker.request({"state": {}})
                finally:
                    timer.join()
            self.assertLess(time.monotonic() - started, 3)
            self.assertIsNotNone(worker.process.poll())
            self.assertFalse(worker.reader.is_alive())

    def test_failed_unconfirmed_action_and_victory_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaises(RuntimeError):
                with RunReport(path, "game", True) as report:
                    report.record({"decision": {"status": "action", "action": {"id": "a"}}})
                    raise RuntimeError("missing result")
            saved = json.loads((path / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["pendingAction"]["id"], "a")
            self.assertEqual(saved["status"], "failed")
            self.assertEqual(saved["confirmedSteps"], [])
            with RunReport(path, "game", True) as report:
                report.record({"decision": {"status": "confirmed", "ruleId": "summon"}})
                report.record({"decision": {"status": "complete"}})
            saved = json.loads((path / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["confirmedSteps"], ["summon"])
            self.assertEqual(saved["status"], "complete")

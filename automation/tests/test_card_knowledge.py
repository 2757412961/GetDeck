import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path


class CardKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "cache.json"

    def knowledge(self, bridge, **kwargs):
        from automation.card_knowledge import CardKnowledge
        knowledge = CardKnowledge(cache_path=self.path, bridge_factory=lambda: bridge, **kwargs)
        self.addCleanup(knowledge.close)
        return knowledge

    def wait_for(self, predicate):
        deadline = time.monotonic() + 2
        while not predicate():
            if time.monotonic() > deadline:
                self.fail("background lookup did not finish")
            time.sleep(0.01)

    def test_identity_is_matched_by_cid_and_base_stats_do_not_replace_visual_state(self):
        bridge = FakeBridge()
        knowledge = self.knowledge(bridge)
        frame = {"cards": [{"cardId": None}, {"cardId": 4007, "faceUp": False}],
                 "promptCards": [{"cardId": 4007, "name": "wrong OCR name"}, {"cardId": 4007}]}
        original = copy.deepcopy(frame)
        knowledge.update(frame)
        self.wait_for(lambda: "4007" in knowledge.snapshot())
        record = knowledge.snapshot()["4007"]
        self.assertEqual(record["password"], 89631139)
        self.assertEqual(record["name"]["zh"], "青眼白龙")
        self.assertEqual(record["data"]["atk"], 3000)
        self.assertEqual(record["text"]["desc"], "测试效果")
        self.assertEqual(bridge.requests, [{"query": "青眼白龙"}])
        self.assertEqual(frame, original)
        record["data"]["atk"] = 999
        self.assertEqual(knowledge.snapshot()["4007"]["data"]["atk"], 3000)

    def test_runtime_exposes_reference_data_in_reports_observations_and_strategy_input(self):
        import numpy as np
        from unittest.mock import Mock, patch
        from automation.config import load_profile
        from automation.runtime import run
        from automation.tests.test_automation import observation, detection, placement_rows
        knowledge = self.knowledge(FakeBridge())
        knowledge.update({"cards": [{"cardId": 4007}]})
        self.wait_for(lambda: "4007" in knowledge.snapshot())
        for execute in (False, True):
            profile = load_profile()
            profile["calibrated"] = True
            profile["layout"] = {"items": {key: {"source": "manual"} for key in
                                           ("extraDeck", "phaseButton", "selfMonster", "selfSpell")}}
            profile["slots"] = placement_rows(profile)
            profile["layout"]["items"]["activationCard"] = {"source": "manual"}
            frame = observation([detection(4007)])
            window = Mock(); window.title = "test"
            window.geometry.return_value = (0, 0, 1920, 1080)
            window.capture.return_value = np.zeros((20, 20, 3), dtype=np.uint8)
            vision = Mock(); vision.analyze.return_value = frame
            worker = Mock(); worker.request.return_value = {"decision": {"status": "waiting"}, "step": "test", "bindings": {}}
            tracker = Mock(); tracker.observe.return_value = ({"stable": False}, None)
            reports, events, states = [], [], []
            def request(value):
                states.append(copy.deepcopy(value["state"]))
                return {"decision": {"status": "waiting"}, "step": "test", "bindings": {}}
            worker.request.side_effect = request
            with tempfile.TemporaryDirectory() as directory, \
                 patch("automation.runtime.GameWindow", return_value=window), \
                 patch("automation.runtime.Vision", return_value=vision), \
                 patch("automation.runtime.Executor"), patch("automation.runtime.Tracker", return_value=tracker), \
                 patch("automation.runtime.NodeBridge", return_value=worker), \
                 patch("automation.runtime.CardKnowledge", return_value=knowledge, create=True), \
                 patch("automation.runtime.write_report", side_effect=lambda image, result, path: reports.append(copy.deepcopy(result))), \
                 patch("automation.runtime.time.sleep"), patch("builtins.print"):
                run(profile, "test", directory, execute=execute, max_frames=1, startup_delay=0, on_event=events.append)
            self.assertEqual(reports[-1]["cardKnowledge"]["4007"]["password"], 89631139)
            self.assertTrue(any(event.get("event") == "card-knowledge" for event in events))
            state = states[0] if execute else next(event["state"] for event in events if event.get("status") == "observed")
            self.assertEqual(state["cardKnowledge"]["4007"]["data"]["atk"], 3000)
    def test_duplicates_use_persistent_cache_and_corrupt_cache_is_ignored(self):
        self.path.write_text("broken", encoding="utf-8")
        first = self.knowledge(FakeBridge())
        first.update({"cards": [{"cardId": 4007}]})
        self.wait_for(lambda: self.path.exists() and "4007" in first.snapshot())
        first.close()
        bridge = FakeBridge()
        second = self.knowledge(bridge)
        for _ in range(5):
            second.update({"cards": [{"cardId": 4007}]})
        self.assertEqual(second.snapshot()["4007"]["password"], 89631139)
        self.assertEqual(bridge.requests, [])

    def test_wrong_identity_and_errors_are_reported_without_retrying_every_frame(self):
        for response in ({"result": [{"cid": 4008, "id": 89631139}]}, {"result": "malformed"}):
            bridge = FakeBridge(response)
            knowledge = self.knowledge(bridge)
            knowledge.update({"cards": [{"cardId": 4007}]})
            events = []
            self.wait_for(lambda: bool(events.extend(knowledge.drain_events()) or events))
            for _ in range(5):
                knowledge.update({"cards": [{"cardId": 4007}]})
            self.assertEqual(knowledge.snapshot(), {})
            self.assertEqual(events[-1]["status"], "error")
            self.assertEqual(len(bridge.requests), 1)
            knowledge.close()

    def test_unknown_facedown_disabled_and_missing_catalog_ids_never_query(self):
        bridge = FakeBridge()
        knowledge = self.knowledge(bridge)
        knowledge.update({"cards": [{"cardId": None}, {"cardId": 4007, "faceUp": False},
                                     {"cardId": -1}, {"cardId": True}, {"cardId": 99999999}]})
        events = []
        self.wait_for(lambda: bool(events.extend(knowledge.drain_events()) or events))
        self.assertEqual(knowledge.snapshot(), {})
        self.assertEqual(bridge.requests, [])
        disabled = self.knowledge(bridge, enabled=False)
        disabled.update({"cards": [{"cardId": 4007}]})
        disabled.close()
        self.assertEqual(disabled.snapshot(), {})
        self.assertEqual(bridge.requests, [])

    def test_hung_lookup_never_blocks_update_or_stop(self):
        bridge = FakeBridge(block=True)
        knowledge = self.knowledge(bridge)
        knowledge.update({"cards": [{"cardId": 4007}]})
        self.assertTrue(bridge.started.wait(2))
        started = time.monotonic()
        for _ in range(10):
            knowledge.update({"cards": [{"cardId": 4007}]})
            self.assertEqual(knowledge.snapshot(), {})
        knowledge.close()
        self.assertLess(time.monotonic() - started, 1)
        self.assertFalse(knowledge.thread.is_alive())
        self.assertEqual(bridge.requests, [{"query": "青眼白龙"}])


class FakeBridge:
    def __init__(self, response=None, block=False):
        self.requests = []
        self.response = response if response is not None else {"result": [
            {"cid": 123, "id": 123, "cn_name": "错误卡片"},
            {"cid": 4007, "id": 89631139, "cn_name": "青眼白龙", "en_name": "Blue-Eyes White Dragon",
             "text": {"types": "龙/光", "desc": "测试效果"},
             "data": {"atk": 3000, "def": 2500, "level": 8, "race": 8192, "attribute": 16}}]}
        self.block = block
        self.started = threading.Event()
        self.stopped = threading.Event()

    def request(self, request):
        self.requests.append(request)
        self.started.set()
        if self.block:
            self.stopped.wait(5)
            raise RuntimeError("closed")
        return self.response

    def close(self):
        self.stopped.set()

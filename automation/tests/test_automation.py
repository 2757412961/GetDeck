import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from automation.bridge import NodeBridge
from automation.config import load_profile, pixels, zone_at
from automation.executor import Executor
from automation.tracker import Tracker
from automation.vision import OCR, Vision, card_quads, find_text, overlap
from automation.window import GameWindow


def observation(cards):
    return {"hud": {"selfLp": 8000, "opponentLp": 8000, "turnNumber": 1,
                    "turnPlayer": "self", "phase": "main1", "chainPending": False, "winner": None},
            "stable": True, "cards": cards, "texts": []}


def detection(card_id, region="hand", x=100):
    return {"cardId": card_id, "region": region, "box": [x, 800 if region == "hand" else 500, x + 70, 950 if region == "hand" else 650]}


def starter_action(state):
    sage = next(c for c in state["cards"] if c["cardId"] == 15964 and c["zone"] == "hand")
    return {"id": "test-summon", "kind": "specialSummon", "cardInstanceId": sage["instanceId"]}


def placement_rows(profile):
    """Build explicit slot geometry for tests that substitute the actual game window."""
    rows = {}
    for key in ("selfMonster", "selfSpell"):
        left, top, right, bottom = profile["regions"][key]
        width = (right - left) / 5
        row = []
        for index in range(5):
            x1, x2 = left + index * width, left + (index + 1) * width
            row.append({"center": [(x1 + x2) / 2, (top + bottom) / 2], "source": "manual", "index": index + 1,
                        "polygon": [[x1, top], [x2, top], [x2, bottom], [x1, bottom]]})
        rows[key] = row
    return rows


class GeometryTests(unittest.TestCase):
    def test_profiles_are_independent_and_roi_names_do_not_collide(self):
        a, b = load_profile(), load_profile()
        a["regions"]["hand"][0] = 0
        self.assertNotEqual(a, b)
        self.assertFalse(b["calibrated"])
        self.assertFalse(set(b["points"]) & set(b["regions"]))

    def test_invalid_roi_is_rejected(self):
        p = load_profile(); p["regions"]["hand"] = [0.8, 0.8, 0.2, 1]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"; path.write_text(json.dumps(p))
            with self.assertRaises(ValueError): load_profile(path)

    def test_normalized_coordinates_scale_and_classify(self):
        p = load_profile()
        self.assertEqual(pixels([0.1, 0.2, 0.9, 0.8], (1000, 2000, 3)), (200, 200, 1800, 800))
        self.assertEqual(zone_at([900, 900, 1000, 1000], (1080, 1920, 3), p), "hand")
        self.assertEqual(overlap([0, 0, 10, 10], [20, 20, 30, 30]), 0)
        self.assertAlmostEqual(overlap([0, 0, 10, 10], [0, 0, 10, 10]), 1)

    def test_quad_detection_handles_blank_and_visible_border(self):
        import cv2
        image = np.zeros((200, 200, 3), dtype=np.uint8)
        self.assertEqual(card_quads(image, [20, 20, 150, 190]), [])
        cv2.line(image, (22, 22), (148, 26), (255, 255, 255), 2)
        self.assertTrue(card_quads(image, [20, 20, 150, 190]))


class OCRTests(unittest.TestCase):
    def test_menu_exact_match_does_not_confuse_normal_and_special_summon(self):
        tokens = [{"text": "特殊召唤", "score": 0.99}]
        self.assertIsNone(find_text(tokens, ["召唤"]))
        self.assertIsNotNone(find_text(tokens, ["特殊召唤"]))

    def test_low_confidence_text_does_not_become_a_button(self):
        ocr = OCR.__new__(OCR); ocr.min_score = 0.85
        ocr.engine = lambda _: SimpleNamespace(txts=["是", "否"], scores=[0.4, 0.99],
                                             boxes=np.array([[[0, 0], [10, 0], [10, 10], [0, 10]]] * 2))
        texts = ocr.read(np.zeros((20, 20, 3), dtype=np.uint8))
        self.assertEqual([t["text"] for t in texts], ["否"])

    def test_hud_requires_observed_values_and_reads_turn_and_phase(self):
        v = Vision.__new__(Vision); v.profile = load_profile()
        image = np.zeros((1000, 2000, 3), dtype=np.uint8)
        image[400:550, 1500:1750] = [255, 0, 0]
        tokens = [{"text": text, "box": box, "score": 1} for text, box in [
            ("8000", [100, 920, 200, 960]), ("7600", [1700, 40, 1800, 80]),
            ("Turn 1", [1550, 420, 1650, 440]), ("Main1", [1550, 460, 1650, 490])]]
        hud = v.hud(image, tokens)
        self.assertEqual((hud["selfLp"], hud["opponentLp"], hud["turnNumber"], hud["phase"]), (8000, 7600, 1, "main1"))
        self.assertEqual(hud["turnPlayer"], "self")
        self.assertIsNone(v.hud(image, [])["selfLp"])


class TrackerTests(unittest.TestCase):
    def starter(self):
        return observation([detection(15964, x=100), detection(9979, x=200), detection(5978, x=300)])

    def test_unknown_card_or_missing_hud_never_becomes_complete_state(self):
        tracker = Tracker(); image = self.starter()
        image["cards"][0]["cardId"] = None
        self.assertIsNone(tracker.observe(image)[0])
        image = self.starter(); image["hud"]["selfLp"] = None
        self.assertIsNone(tracker.observe(image)[0])

    def test_state_does_not_advance_just_because_an_action_was_sent(self):
        tracker = Tracker(); state, error = tracker.observe(self.starter())
        self.assertIsNone(error)
        action = starter_action(state)
        tracker.record_action(action, state)
        state2, _ = tracker.observe(self.starter())
        self.assertEqual(tracker.card(action["cardInstanceId"])["zone"], "hand")
        self.assertIsNotNone(tracker.pending)
        field = self.starter(); field["cards"][0] = detection(15964, "selfMonster", 450)
        state3, error = tracker.observe(field)
        self.assertIsNone(error)
        self.assertIsNone(tracker.pending)
        self.assertEqual(tracker.card(action["cardInstanceId"])["zone"], "monster")
        self.assertGreater(state3["revision"], state2["revision"])

    def test_unstable_or_resolving_frame_does_not_commit_summon_metadata(self):
        tracker = Tracker()
        state, _ = tracker.observe(self.starter())
        action = starter_action(state)
        tracker.record_action(action, state)
        field = self.starter()
        field["cards"][0] = detection(15964, "selfMonster", 450)
        field["hud"]["chainPending"] = True
        tracker.observe(field)
        self.assertIsNotNone(tracker.pending)
        field["hud"]["chainPending"] = False
        observed, _ = tracker.observe(field)
        self.assertIsNone(tracker.pending)
        self.assertIsNone(next(c for c in observed["cards"] if c["instanceId"] == action["cardInstanceId"])["negated"])

    def test_missing_tracked_card_and_opponent_interference_are_not_ignored(self):
        tracker = Tracker(); tracker.observe(self.starter())
        image = self.starter(); image["cards"].pop()
        self.assertIsNone(tracker.observe(image)[0])
        image = self.starter(); image["cards"].append(detection(9575, "opponent"))
        state, _ = tracker.observe(image)
        self.assertTrue(state["interrupted"])

    def test_material_attachment_requires_explicit_verification(self):
        tracker = Tracker(); state, _ = tracker.observe(self.starter())
        source = next(c for c in tracker.cards if c["cardId"] == 16473)
        target = next(c for c in tracker.cards if c["cardId"] == 12544)
        source["zone"] = "grave"; target.update(zone="monster", faceUp=True, negated=False)
        action = {"id": "attach", "kind": "activateEffect", "effect": "attachUtopiforce",
                  "cardInstanceId": source["instanceId"], "targetInstanceId": target["instanceId"]}
        state["cards"] = copy.deepcopy(tracker.cards)
        tracker.record_action(action, state)
        tracker._reconcile(self.starter(), {})
        self.assertEqual(source["zone"], "grave")
        tracker.pending["evidence"] = {"materialVerified": source["instanceId"]}
        tracker._reconcile(self.starter(), {})
        self.assertEqual(source["zone"], "material")


class InputGuardsTests(unittest.TestCase):
    def fake_window(self):
        window = GameWindow.__new__(GameWindow)
        window.hwnd = 42; window.user = SimpleNamespace(GetForegroundWindow=lambda: 42)
        window.stop_requested = Mock(return_value=False)
        window.geometry = Mock(return_value=(10, 20, 1000, 600))
        return window

    def test_focus_loss_resize_and_f8_stop_before_any_input(self):
        w = self.fake_window(); self.assertEqual(w.guard(), (10, 20, 1000, 600))
        with self.assertRaises(InterruptedError): w.guard((10, 20, 900, 600))
        w.user.GetForegroundWindow = lambda: 99
        with self.assertRaises(InterruptedError): w.guard()
        w.user.GetForegroundWindow = lambda: 42; w.stop_requested.return_value = True
        with self.assertRaises(InterruptedError): w.guard()

    def test_unprepared_action_never_sends_input(self):
        window = Mock(); executor = Executor(window, Mock(), Tracker(), load_profile())
        with self.assertRaises(RuntimeError): executor.execute({"id": "unknown"})
        window.click.assert_not_called()

    def test_same_action_id_cannot_reuse_menu_for_different_parameters(self):
        window = Mock()
        window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock()
        vision.texts.return_value = [{"text": "回合结束", "box": [10, 10, 50, 25], "score": 1}]
        tracker = Tracker()
        state, _ = tracker.observe(observation([]))
        vision.hud.return_value = state
        executor = Executor(window, vision, tracker, load_profile())
        action = {"id": "a", "kind": "endTurn"}
        with patch("automation.executor.time.sleep"):
            executor.probe(action, state)
        window.click.reset_mock()
        with self.assertRaises(RuntimeError):
            executor.execute({**action, "kind": "normalSummon"})
        window.click.assert_not_called()

    def test_phase_change_after_menu_verification_blocks_action_click(self):
        window = Mock()
        window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock()
        vision.texts.return_value = [{"text": "回合结束", "box": [10, 10, 50, 25], "score": 1}]
        tracker = Tracker()
        state, _ = tracker.observe(observation([]))
        vision.hud.return_value = state
        executor = Executor(window, vision, tracker, load_profile())
        action = {"id": "end", "kind": "endTurn"}
        with patch("automation.executor.time.sleep"):
            self.assertTrue(executor.probe(action, state))
        window.click.reset_mock()
        vision.hud.return_value = {**state, "phase": "end"}
        with self.assertRaisesRegex(RuntimeError, "阶段"):
            executor.execute(action)
        window.click.assert_not_called()

    def test_prompt_card_change_after_verification_blocks_response_click(self):
        window = Mock()
        window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock()
        vision.texts.return_value = [
            {"text": text, "box": box, "score": 1} for text, box in (
                ("是否发动效果？", [480, 400, 690, 426]), ("是", [500, 480, 530, 507]), ("否", [620, 480, 650, 507]))]
        tracker = Tracker()
        state, _ = tracker.observe(observation([]))
        state["promptPending"] = True
        vision.hud.return_value = state
        vision.activation_cards.return_value = [{"cardId": 11076}]
        executor = Executor(window, vision, tracker, load_profile())
        action = {"id": "burn", "kind": "activateEffect", "cardInstanceId": "11076:0", "effect": "manipulatorBurn"}
        self.assertTrue(executor.probe(action, state))
        vision.activation_cards.return_value = [{"cardId": 9575}]
        with self.assertRaisesRegex(RuntimeError, "来源卡图"):
            executor.execute(action)
        window.click.assert_not_called()

    def test_wrong_selection_prompt_cannot_click_matching_card(self):
        window = Mock()
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock()
        vision.texts.return_value = [{"text": "请选择效果的对象", "box": [480, 460, 700, 490], "score": 1}]
        vision.card_in_dialog.return_value = [540, 520, 600, 610]
        executor = Executor(window, vision, Tracker(), load_profile())
        with patch("automation.executor.time.monotonic", side_effect=[0, 0, 2]), patch("automation.executor.time.sleep"):
            self.assertIsNone(executor.select_card(12544, "material", timeout=1, optional=True))
        vision.card_in_dialog.assert_not_called()
        window.click.assert_not_called()

    def test_source_identity_is_rechecked_before_opening_its_menu(self):
        tracker = Tracker()
        state, _ = tracker.observe(observation([detection(15964), detection(9979, x=200), detection(5978, x=300)]))
        window = Mock(); window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock(); vision.recognizer.identify.return_value = {"cardId": 9979}
        vision.hud.return_value = state
        vision.texts.return_value = []
        executor = Executor(window, vision, tracker, load_profile())
        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            executor.probe(starter_action(state), state)
        window.click.assert_not_called()

    def test_live_execution_requires_calibrated_layout_before_loading_models(self):
        from automation.runtime import run
        with tempfile.TemporaryDirectory() as directory, patch("automation.runtime.GameWindow"):
            with self.assertRaisesRegex(RuntimeError, "calibrate"):
                run(load_profile(), "emulator", directory, execute=True)


class BridgeTests(unittest.TestCase):
    def test_real_rust_wasm_hash_worker_and_input_validation(self):
        with NodeBridge("strategy/vision-bridge.mjs") as bridge:
            rgba = base64.b64encode(bytes(128 * 128 * 4)).decode()
            result = bridge.request({"crops": [{"rgba": rgba, "type": "standard"}]})
            self.assertEqual(len(result["matches"][0]["hash"]), 64)
            self.assertEqual(len(result["matches"][0]["matches"]), 3)
            with self.assertRaises(RuntimeError): bridge.request({"crops": [{"rgba": "AA=="}]})

    def test_tracker_observations_drive_real_node_strategy_without_prebaked_decisions(self):
        tracker = Tracker()
        image = observation([detection(15964, x=100), detection(9979, x=200), detection(5978, x=300)])
        state, error = tracker.observe(image); self.assertIsNone(error)
        with NodeBridge("strategy/service.mjs") as bridge:
            plan = bridge.request({"command": "prepare", "state": state})
            self.assertEqual(plan["decision"]["status"], "probe")
            state["legalActions"] = [plan["decision"]["action"]]
            response = bridge.request({"state": state})
            self.assertEqual(response["decision"]["status"], "action")
            self.assertEqual(response["decision"]["action"]["kind"], "specialSummon")
            tracker.record_action(response["decision"]["action"], state)
            image["cards"][0] = detection(15964, "selfMonster", x=450)
            state, error = tracker.observe(image); self.assertIsNone(error)
            response = bridge.request({"state": state})
            self.assertEqual(response["decision"]["status"], "confirmed")
            self.assertEqual(response["step"], "normal")

    def run_visual_frames(self, frames):
        from automation.runtime import run
        profile = load_profile(); profile["calibrated"] = True
        profile["cardKnowledge"] = {"enabled": False}
        profile["layout"] = {"items": {k: {"source": "manual"} for k in ("extraDeck", "phaseButton", "selfMonster", "selfSpell")}}
        profile["slots"] = placement_rows(profile)
        profile["layout"]["items"]["activationCard"] = {"source": "manual"}
        window = Mock(); window.title = "test emulator"
        window.geometry.return_value = (0, 0, 1920, 1080); window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock(); vision.analyze.side_effect = frames
        executor = Mock(); executor.probe.return_value = True; executor.execute.return_value = {}; executor.trace = []
        with tempfile.TemporaryDirectory() as directory, \
            patch("automation.runtime.GameWindow", return_value=window), \
            patch("automation.runtime.Vision", return_value=vision), \
            patch("automation.runtime.Executor", return_value=executor), \
            patch("automation.runtime.write_report"), patch("automation.runtime.time.sleep"), patch("builtins.print"):
            run(profile, "emulator", directory, execute=True, max_frames=len(frames))
            entries = [json.loads(line) for line in (Path(directory) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        return executor, entries

    def test_runtime_loop_dispatches_once_and_confirms_from_new_visual_observation(self):
        first = observation([detection(15964), detection(9979, x=200), detection(5978, x=300)])
        second = copy.deepcopy(first); second["cards"][0] = detection(15964, "selfMonster", 450)
        executor, entries = self.run_visual_frames([first, second])
        self.assertEqual(executor.execute.call_count, 1)
        self.assertEqual([e["decision"]["status"] for e in entries if "decision" in e], ["action", "confirmed"])

    def test_unknown_yes_no_prompt_blocks_probe_before_any_input(self):
        first = observation([detection(15964), detection(9979, x=200), detection(5978, x=300)])
        first["texts"] = [{"text": "是", "box": [500, 500, 520, 520], "score": 1},
                          {"text": "否", "box": [550, 500, 570, 520], "score": 1}]
        executor, entries = self.run_visual_frames([first])
        executor.probe.assert_not_called()
        executor.execute.assert_not_called()
        self.assertTrue(any(e.get("ruleCheck", {}).get("status") == "unsupported" for e in entries))


if __name__ == "__main__":
    unittest.main()

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from automation.board import PublicBoard, unsupported_board
from automation.config import DEFAULT, classify_zone, load_profile
from automation.layout import estimate_layout
from automation.tracker import Tracker
from automation.vision import CardRecognizer, Vision


def entry(region, cid=9575, box=None, **extra):
    return {"region": region, "cardId": cid, "name": "matched card" if cid is not None else None,
            "box": box or [500, 300, 570, 400], **extra}


class BoardTests(unittest.TestCase):
    def test_vision_report_includes_opponent_region_and_public_snapshot(self):
        vision = Vision.__new__(Vision)
        vision.profile = load_profile(); vision.previous = None; vision.public_board = PublicBoard()
        image = np.zeros((1000, 1600, 3), dtype=np.uint8)
        vision.detector = Mock()
        vision.detector.detect.side_effect = lambda panel: [entry("ignored", box=[770, 250, 830, 350])] if panel.shape == image.shape else []
        vision.recognizer = Mock()
        vision.recognizer.identify.return_value = {"cardId": 9575, "name": "test card", "rotation": 180, "candidates": []}
        vision.texts = lambda _: []
        result = vision.analyze(image)
        self.assertEqual(result["cards"][0]["region"], "opponentMonster")
        self.assertEqual(result["cards"][0]["controller"], "opponent")
        self.assertEqual(result["publicField"]["opponent"]["monster"][0]["cardId"], 9575)

    def test_each_side_gets_separate_monster_spell_field_and_pile_regions(self):
        p = load_profile()
        for region in ("selfMonster", "selfSpell", "selfField", "selfGrave", "selfBanished",
                       "opponentMonster", "opponentSpell", "opponentField", "opponentGrave", "opponentBanished"):
            l, t, r, b = p["regions"][region]
            x, y = (l + r) * 500, (t + b) * 500
            info = classify_zone([x - 1, y - 1, x + 1, y + 1], (1000, 1000, 3), p)
            self.assertEqual(info["region"], region)
            self.assertEqual(info["controller"], "self" if region.startswith("self") else "opponent")
        self.assertNotIn("opponent", p["regions"])

    def test_five_slots_are_screen_columns_and_shared_zones_have_no_assumed_controller(self):
        p = load_profile()
        for region in ("selfMonster", "opponentSpell"):
            l, t, r, b = p["regions"][region]
            for index in range(5):
                x, y = (l + (index + 0.5) * (r - l) / 5) * 1000, (t + b) * 500
                info = classify_zone([x - 1, y - 1, x + 1, y + 1], (1000, 1000, 3), p)
                self.assertEqual(info["slot"], index + 1)
        for region in ("extraMonsterLeft", "extraMonsterRight"):
            l, t, r, b = p["regions"][region]
            x, y = (l + r) * 500, (t + b) * 500
            info = classify_zone([x - 1, y - 1, x + 1, y + 1], (1000, 1000, 3), p)
            self.assertTrue(info["shared"])
            self.assertIsNone(info["controller"])

    def test_same_card_on_both_sides_does_not_merge_and_unknown_spell_stays_unknown(self):
        board = PublicBoard()
        result = {"cards": [entry("selfMonster"), entry("opponentMonster"), entry("opponentSpell", None)]}
        first = board.observe(result)
        a, b = first["self"]["monster"][0], first["opponent"]["monster"][0]
        self.assertNotEqual(a["instanceId"], b["instanceId"])
        self.assertIsNone(a["owner"])
        unknown = first["opponent"]["spell"][0]
        self.assertIsNone(unknown["cardId"])
        self.assertIsNone(unknown["faceUp"])
        self.assertEqual(board.observe(result)["opponent"]["monster"][0]["instanceId"], b["instanceId"])
        self.assertIsNotNone(unsupported_board(first))

    def test_shared_control_requires_explicit_evidence_and_never_comes_from_screen_half(self):
        board = PublicBoard()
        result = board.observe({"cards": [entry("extraMonsterRight", controller="self")]})
        self.assertIsNone(result["shared"][0]["controller"])
        self.assertEqual(len(result["unassigned"]), 1)
        result = board.observe({"cards": [entry("extraMonsterRight", controller="self", controllerEvidence="history")]})
        self.assertEqual(result["shared"][0]["controller"], "self")
        self.assertEqual(result["unassigned"], [])
        self.assertIsNotNone(unsupported_board(result))

    def test_public_occupancy_is_current_frame_only_and_never_proves_an_empty_board(self):
        board = PublicBoard()
        board.observe({"cards": [entry("opponentField")]})
        current = board.observe({"cards": []})
        self.assertEqual(current["opponent"]["field"], [])
        self.assertEqual(current["coverage"], "detected-only")

    def test_observe_only_can_start_mid_duel_with_unknown_opponent_and_non_deck_cards(self):
        tracker = Tracker(strict_start=False)
        result = {"stable": True, "cards": [entry("selfMonster", 1), entry("opponentSpell", None)],
                  "hud": {"selfLp": 4000, "opponentLp": 8000, "turnNumber": 6,
                          "turnPlayer": "opponent", "phase": "main1", "chainPending": False, "winner": None}}
        state, error = tracker.observe(result)
        self.assertIsNone(error)
        self.assertEqual(state["publicField"]["self"]["monster"][0]["cardId"], 1)
        self.assertIsNone(state["publicField"]["opponent"]["spell"][0]["cardId"])
        self.assertIsNone(state["normalSummonAvailable"])
        self.assertEqual(state["cards"], [])

    def test_old_profiles_keep_custom_hand_but_require_review_of_new_regions(self):
        old = load_profile(); old.update(version=1, calibrated=True)
        old["regions"] = {k: v for k, v in old["regions"].items() if k in ("hand", "selfMonster", "selfSpell", "phase", "selfLp", "opponentLp", "detail", "dialog")}
        old["regions"]["hand"] = [0.2, 0.8, 0.9, 1]
        old["regions"]["opponent"] = [0.2, 0.1, 0.8, 0.4]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.json"; path.write_text(json.dumps(old), encoding="utf-8")
            new = load_profile(path)
        self.assertEqual(new["version"], 2)
        self.assertEqual(new["regions"]["hand"], old["regions"]["hand"])
        self.assertFalse(new["calibrated"])
        self.assertNotIn("opponent", new["regions"])

    def test_both_main_rows_refine_independently_without_overlapping_shared_regions(self):
        detections = []
        for y in (0.3, 0.62):
            for x in (0.32, 0.5, 0.68):
                detections.append({"confidence": 0.95, "box": [(x - 0.03) * 1000, (y - 0.06) * 1000, (x + 0.03) * 1000, (y + 0.06) * 1000]})
        result = estimate_layout(np.zeros((1000, 1600, 3), dtype=np.uint8), load_profile())
        # Generate evidence in this image's pixel coordinates, not square-image coordinates.
        for d in detections: d["box"][0] *= 1.6; d["box"][2] *= 1.6
        result = estimate_layout(np.zeros((1000, 1600, 3), dtype=np.uint8), load_profile(), detections=detections)
        for key in ("selfMonster", "opponentMonster"):
            self.assertEqual(result["layout"]["items"][key]["source"], "yolo+template")
        self.assertGreaterEqual(result["regions"]["selfMonster"][1], DEFAULT["regions"]["extraMonsterLeft"][3])
        self.assertLessEqual(result["regions"]["opponentMonster"][3], DEFAULT["regions"]["extraMonsterLeft"][1])

    def test_rotated_recognition_tries_both_orientations_and_reports_selected_rotation(self):
        recognizer = CardRecognizer.__new__(CardRecognizer)
        recognizer.profile = load_profile()
        image = np.zeros((186, 130, 3), dtype=np.uint8)
        image[:93] = 255
        # Only the upside-down view carries the marker used by this fake matching service.
        recognizer._queries = lambda view, bounds: [{"marker": int(view[0, 0, 0])}]
        recognizer.bridge = Mock()
        def respond(request):
            return {"matches": [{"matches": [{"id": "1", "name": "test", "distance": 0 if q["marker"] == 0 else 80},
                                               {"id": "2", "name": "alternate", "distance": 100}]} for q in request["crops"]]}
        recognizer.bridge.request.side_effect = respond
        result = recognizer.identify(image, [0, 0, 130, 186], rotations=(0, 180))
        self.assertEqual(result["cardId"], 1)
        self.assertEqual(result["rotation"], 180)

    def test_opponent_occupancy_stops_execution_before_any_menu_probe(self):
        from automation.runtime import run
        profile = load_profile(); profile["calibrated"] = True
        profile["layout"] = {"items": {k: {"source": "manual"} for k in ("extraDeck", "phaseButton", "selfMonster", "selfSpell")}}
        from automation.tests.test_automation import placement_rows
        profile["slots"] = placement_rows(profile)
        profile["layout"]["items"]["activationCard"] = {"source": "manual"}
        frame = {"stable": True, "cards": [entry("opponentSpell", None)],
                 "hud": {"selfLp": 8000, "opponentLp": 8000, "turnNumber": 1,
                         "turnPlayer": "self", "phase": "main1", "chainPending": False, "winner": None}}
        window = Mock(); window.title = "test"
        window.geometry.return_value = window.guard.return_value = (0, 0, 1920, 1080)
        window.capture.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
        vision = Mock(); vision.analyze.return_value = frame
        executor = Mock(); executor.trace = []
        with tempfile.TemporaryDirectory() as directory, patch("automation.runtime.GameWindow", return_value=window), \
             patch("automation.runtime.Vision", return_value=vision), patch("automation.runtime.Executor", return_value=executor), \
             patch("automation.runtime.write_report"), patch("automation.runtime.time.sleep"), patch("builtins.print"):
            with self.assertRaises(RuntimeError): run(profile, "test", directory, execute=True, max_frames=1)
        executor.probe.assert_not_called()
        executor.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()

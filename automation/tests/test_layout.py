import copy
import unittest
from unittest.mock import patch

import numpy as np

from automation.config import load_profile
from automation.layout import detect_layout, estimate_layout, render_layout


class LayoutTests(unittest.TestCase):
    def image(self):
        return np.zeros((1080, 1920, 3), dtype=np.uint8)

    def token(self, text, box, score=0.99):
        return {"text": text, "box": box, "score": score}

    def test_empty_field_still_proposes_all_regions_without_claiming_detection(self):
        p = load_profile(); before = copy.deepcopy(p)
        result = estimate_layout(self.image(), p)
        self.assertEqual(result["regions"], p["regions"])
        self.assertEqual(p, before)
        self.assertFalse(result["calibrated"])
        self.assertFalse(result["layout"]["reviewed"])
        self.assertTrue(all(v["source"] == "template" for v in result["layout"]["items"].values()))

    def test_lp_and_phase_are_refined_from_ocr_anchors(self):
        tokens = [self.token("LP", [65, 970, 100, 1000]), self.token("8000", [110, 965, 200, 1005]),
                  self.token("LP", [1550, 40, 1595, 75]), self.token("6000", [1600, 40, 1720, 80]),
                  self.token("Turn 2", [1470, 440, 1540, 463]), self.token("Main1", [1460, 465, 1550, 495]),
                  self.token("360", [380, 450, 430, 480])]
        result = estimate_layout(self.image(), load_profile(), tokens)
        for key in ("selfLp", "opponentLp", "phase", "phaseButton"):
            self.assertEqual(result["layout"]["items"][key]["source"], "ocr")
        l, t, r, b = result["regions"]["phase"]
        self.assertLess(l, 1460 / 1920); self.assertGreater(b, 495 / 1080)
        self.assertEqual(result["points"]["phaseButton"], [(l + r) / 2, (t + b) / 2])

    def test_low_confidence_or_ambiguous_lp_is_left_as_template(self):
        result = estimate_layout(self.image(), load_profile(), [
            self.token("Main1", [1460, 465, 1550, 495], 0.3),
            self.token("8000", [110, 965, 200, 1005]), self.token("4000", [230, 965, 300, 1005])])
        self.assertEqual(result["layout"]["items"]["phase"]["source"], "template")
        self.assertEqual(result["layout"]["items"]["selfLp"]["source"], "template")

    def test_card_detections_expand_hand_without_shrinking_to_current_hand(self):
        detections = [{"box": [350, 855, 500, 1079], "confidence": 0.95}]
        result = estimate_layout(self.image(), load_profile(), detections=detections)
        self.assertLess(result["regions"]["hand"][0], 350 / 1920)
        self.assertGreaterEqual(result["regions"]["hand"][2], 0.77)
        self.assertEqual(result["layout"]["items"]["hand"]["source"], "yolo+template")
        self.assertEqual(result["layout"]["items"]["selfMonster"]["source"], "template")

    def test_viewport_is_preserved_and_portrait_requires_manual_layout(self):
        p = load_profile(); p["viewport"] = [0.1, 0.1, 0.9, 0.9]
        result = estimate_layout(np.zeros((1280, 720, 3), dtype=np.uint8), p)
        self.assertEqual(result["viewport"], p["viewport"])
        self.assertEqual(result["referenceSize"], [720, 1280])
        self.assertFalse(result["layout"]["landscape"])
        self.assertFalse(result["calibrated"])

    def test_small_crop_is_rejected_and_preview_keeps_image_size(self):
        with self.assertRaises(ValueError): estimate_layout(np.zeros((100, 200, 3), dtype=np.uint8), load_profile())
        image = self.image(); result = estimate_layout(image, load_profile())
        preview = render_layout(image, result)
        self.assertEqual(preview.shape, image.shape)
        self.assertFalse(image.any())
        self.assertFalse(preview.any())  # No evidence must not produce precise-looking boxes.
        self.assertTrue(render_layout(image, result, show_auxiliary=True).any())

    def test_model_failure_is_reported_and_does_not_mark_layout_calibrated(self):
        with patch("automation.vision.OCR", side_effect=RuntimeError("OCR unavailable")), \
             patch("automation.vision.Detector", side_effect=RuntimeError("YOLO unavailable")):
            result = detect_layout(self.image(), load_profile())
        self.assertFalse(result["calibrated"])
        self.assertTrue(any("OCR unavailable" in w for w in result["layout"]["warnings"]))
        self.assertTrue(any("YOLO unavailable" in w for w in result["layout"]["warnings"]))


if __name__ == "__main__":
    unittest.main()

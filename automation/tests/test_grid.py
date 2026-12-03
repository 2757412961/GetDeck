import unittest
from unittest.mock import patch

import cv2
import numpy as np

from automation.config import classify_zone, load_profile
from automation.grid import fit_board
from automation.layout import estimate_layout, unverified_targets


class GridTests(unittest.TestCase):
    def anchors(self):
        # Perspective, translation and skew are deliberately different from the default template.
        transform = np.float32([[105, 2, 370], [1, 108, 110], [0.002, -0.012, 1]])
        poly = np.float32([[-0.2, -0.3], [0.2, -0.3], [0.35, -0.15], [0.35, 0.15],
                           [0.2, 0.3], [-0.2, 0.3], [-0.35, 0.15], [-0.35, -0.15]])
        anchors = []
        for region, row, cols in [("opponentMonster", 1, (0, 3)), ("selfMonster", 3, (1, 2)), ("selfSpell", 4, (1, 4))]:
            for col in cols:
                center = cv2.perspectiveTransform(np.float32([[[col, row]]]), transform)[0, 0]
                points = cv2.perspectiveTransform((poly + [col, row]).astype(np.float32)[None], transform)[0]
                anchors.append({"region": region, "row": row, "column": col, "center": center.tolist(), "polygon": points.tolist()})
        return anchors, transform

    def test_fit_recovers_positions_from_observed_borders_instead_of_template_centers(self):
        image = np.zeros((800, 1300, 3), dtype=np.uint8)
        anchors, transform = self.anchors()
        result = fit_board(image, anchors)
        self.assertTrue(result["verified"])
        self.assertLess(result["rmsPixels"], 0.01)
        projected = result["slots"]["opponentSpell"][2]
        expected = cv2.perspectiveTransform(np.float32([[[2, 0]]]), transform)[0, 0]
        np.testing.assert_allclose(np.array(projected["center"]) * [1300, 800], expected, atol=0.01)
        self.assertEqual(projected["source"], "grid-fit")
        self.assertEqual(result["slots"]["selfMonster"][1]["source"], "edges")

    def test_sparse_collinear_or_inconsistent_evidence_does_not_authorize_a_grid(self):
        image = np.zeros((800, 1300, 3), dtype=np.uint8)
        anchors, _ = self.anchors()
        self.assertFalse(fit_board(image, anchors[:4])["verified"])
        for a in anchors: a["row"] = 3
        self.assertFalse(fit_board(image, anchors)["verified"])
        anchors, _ = self.anchors()
        anchors[-1]["center"] = [100, 700]
        self.assertFalse(fit_board(image, anchors)["verified"])

    def test_board_fit_does_not_invent_an_extra_deck_click_target(self):
        image = np.zeros((800, 1300, 3), dtype=np.uint8)
        anchors, _ = self.anchors()
        with patch("automation.grid.border_anchors", return_value=anchors):
            profile = estimate_layout(image, load_profile())
        self.assertTrue(profile["layout"]["grid"]["verified"])
        self.assertIn("extraDeck", unverified_targets(profile))
        self.assertNotIn("selfMonster", unverified_targets(profile))
        self.assertFalse(profile["calibrated"])
        profile["layout"]["items"]["extraDeck"] = {"source": "manual"}
        self.assertNotIn("extraDeck", unverified_targets(profile))

    def test_classification_uses_fitted_cells_and_not_five_equal_screen_intervals(self):
        image = np.zeros((800, 1300, 3), dtype=np.uint8)
        anchors, _ = self.anchors()
        profile = load_profile(); profile["slots"] = fit_board(image, anchors)["slots"]
        cell = profile["slots"]["selfMonster"][3]
        x, y = np.array(cell["center"]) * [1300, 800]
        info = classify_zone([x - 1, y - 1, x + 1, y + 1], image.shape, profile)
        self.assertEqual((info["region"], info["slot"]), ("selfMonster", 4))


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import Mock

import numpy as np

from automation.board import PublicBoard
from automation.config import load_profile
from automation.duel_rules import check_action, observe_window
from automation.session import calibration_issue
from automation.tests.test_automation import placement_rows
from automation.vision import Vision


def token(text, x=600, y=440, width=220):
    return {"text": text, "box": [x, y, x + width, y + 20], "score": 1.0}


class DuelRuleTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile()
        self.shape = (1080, 1920, 3)
        self.buttons = [token("是", y=530, width=40), token("否", x=700, y=530, width=40)]

    def test_activation_uses_only_the_card_image_associated_with_the_prompt(self):
        args = (self.profile, self.shape, {"manipulator": "no43"})
        state = {"chainPending": False, "cards": [{"instanceId": "no43", "cardId": 11076}]}
        question = [token("是否发动效果？"), *self.buttons]
        self.assertEqual(observe_window(state, question, *args, [{"cardId": 11076}]),
                         {"kind": "card-effect", "sourceInstanceId": "no43", "effect": "manipulatorBurn"})
        for cards in ([], [{"cardId": 9575}], [{"cardId": None}], [{"cardId": 11076}, {"cardId": None}]):
            with self.subTest(cards=cards):
                self.assertEqual(observe_window(state, question, *args, cards)["kind"], "unknown-prompt")
        self.assertEqual(observe_window(state, self.buttons[:1], *args, [{"cardId": 11076}])["kind"], "unknown-prompt")
        name_only = [token("是否发动编号43 魂魄傀儡鬼的效果？"), *self.buttons]
        self.assertEqual(observe_window(state, name_only, *args, [])["kind"], "unknown-prompt")
        self.assertEqual(observe_window(state, [*question, token("CHAIN 10")], *args, [{"cardId": 11076}])["kind"],
                         "chain-or-unknown")

    def test_only_calibrated_thumbnail_region_supplies_activation_cards(self):
        vision = Vision.__new__(Vision)
        vision.profile = self.profile
        vision.detector = Mock()
        vision.detector.detect.return_value = [{"box": [4, 5, 34, 45]}]
        vision.recognizer = Mock()
        vision.recognizer.identify.return_value = {"cardId": 11076}
        image = np.zeros((100, 200, 3), dtype=np.uint8)
        self.assertEqual(vision.activation_cards(image), [])
        vision.detector.detect.assert_not_called()
        self.profile["regions"]["activationCard"] = [0.4, 0.3, 0.7, 0.8]
        self.profile["layout"] = {"items": {"activationCard": {"source": "manual"}}}
        self.assertEqual(vision.activation_cards(image), [{"cardId": 11076, "box": [84, 35, 114, 75]}])
        self.assertEqual(vision.detector.detect.call_args.args[0].shape, (50, 60, 3))

    def test_selection_does_not_accept_card_name_text_without_a_visual_match(self):
        vision = Vision.__new__(Vision)
        vision.profile = self.profile
        vision.detector = Mock()
        vision.detector.detect.return_value = []
        vision.texts = Mock(return_value=[token("编号43 魂魄傀儡鬼 灵魂人偶")])
        self.assertIsNone(vision.card_in_dialog(np.zeros(self.shape, dtype=np.uint8), 11076))
        vision.texts.assert_not_called()

    def test_activation_thumbnail_is_kept_out_of_public_board(self):
        image = np.zeros(self.shape, dtype=np.uint8)
        vision = Vision.__new__(Vision)
        vision.profile = self.profile
        vision.previous = None
        vision.public_board = PublicBoard()
        vision.texts = Mock(return_value=[token("是否发动效果？"), *self.buttons])
        thumbnail = [560, 590, 620, 680]
        monster = [830, 590, 890, 680]
        vision.activation_cards = Mock(return_value=[{"cardId": 11076, "box": thumbnail}])
        vision.detector = Mock()
        vision.detector.detect.side_effect = lambda panel: ([{"box": thumbnail}, {"box": monster}]
                                                           if panel.shape == image.shape else [])
        vision.recognizer = Mock()
        vision.recognizer.identify.return_value = {"cardId": 9575}
        result = vision.analyze(image)
        self.assertEqual([card["cardId"] for card in result["promptCards"]], [11076])
        self.assertEqual([card["box"] for card in result["publicField"]["self"]["monster"]], [monster])

    def test_main_phase_and_normal_summon_allowance_checked_separately(self):
        state = {"stable": True, "phase": "main1", "turnNumber": 1, "turnPlayer": "self",
                 "interrupted": False, "normalSummonAvailable": True,
                 "duelWindow": {"kind": "no-visible-prompt"},
                 "cards": [{"instanceId": "normal", "cardId": 9979, "owner": "self", "zone": "hand"}]}
        action = {"kind": "normalSummon", "cardInstanceId": "normal"}
        self.assertEqual(check_action(state, action)["status"], "probe")
        self.assertEqual(check_action({**state, "phase": "battle"}, action)["status"], "rejected")
        self.assertEqual(check_action({**state, "normalSummonAvailable": False}, action)["status"], "rejected")
        self.assertEqual(check_action({**state, "duelWindow": {"kind": "chain-or-unknown"}}, action)["status"], "wait")

    def test_quick_play_spell_requires_prior_set_and_named_opponent_window(self):
        card = {"cardId": 5978, "instanceId": "wok", "owner": "self", "zone": "spell", "setTurn": 1, "faceUp": False}
        state = {"stable": True, "phase": "draw", "turnNumber": 2, "turnPlayer": "opponent",
                 "interrupted": False, "duelWindow": {"kind": "card-effect", "sourceInstanceId": "wok",
                                                       "effect": "wokActivate"}, "cards": [card]}
        action = {"kind": "activateSpell", "cardInstanceId": "wok", "tributeInstanceId": "dragon", "stat": "atk"}
        self.assertEqual(check_action(state, action)["status"], "probe")
        self.assertEqual(check_action({**state, "duelWindow": {"kind": "no-visible-prompt"}}, action)["status"], "wait")
        for change in ({"zone": "hand"}, {"setTurn": 2}, {"setTurn": None}):
            with self.subTest(change=change):
                self.assertEqual(check_action({**state, "cards": [{**card, **change}]}, action)["status"], "rejected")

    def test_unknown_effect_returns_unsupported(self):
        state = {"stable": True, "phase": "main1", "turnNumber": 1, "turnPlayer": "self",
                 "interrupted": False, "duelWindow": {"kind": "no-visible-prompt"},
                 "cards": [{"instanceId": "normal", "cardId": 9979, "owner": "self", "zone": "monster"}]}
        self.assertEqual(check_action(state, {"kind": "activateEffect", "effect": "new", "cardInstanceId": "normal"})["status"],
                         "unsupported")

    def test_execution_readiness_requires_actual_slot_geometry(self):
        self.profile["calibrated"] = True
        self.profile["layout"] = {"items": {name: {"source": "manual"} for name in
                                            ("extraDeck", "phaseButton", "selfMonster", "selfSpell")}}
        self.assertIn("逐格", calibration_issue(self.profile))
        self.profile["slots"] = placement_rows(self.profile)
        self.assertIn("卡图", calibration_issue(self.profile))
        self.profile["layout"]["items"]["activationCard"] = {"source": "manual"}
        self.assertEqual(calibration_issue(self.profile), "")

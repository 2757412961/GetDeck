import unittest

from automation.config import load_profile
from automation.duel_rules import check_action, effect_dialog, observe_window, prompt_names
from automation.session import calibration_issue
from automation.tests.test_automation import placement_rows


def token(text, x=600, y=440, width=220):
    return {"text": text, "box": [x, y, x + width, y + 20], "score": 1.0}


class DuelRuleTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile()
        self.shape = (1080, 1920, 3)
        self.buttons = [token("是", y=530, width=40), token("否", x=700, y=530, width=40)]

    def test_wrapped_full_name_required_for_activation_prompt(self):
        name = "编号39 希望皇霍普"
        question = token("是否发动效果？")
        full_title = token(name, y=410)
        self.assertIsNotNone(effect_dialog([full_title, question, *self.buttons], self.profile, self.shape, (name,)))
        for frame in (
            [token("是否发动混沌编号39 希望皇霍普雷的效果？"), *self.buttons],
            [token(name, x=1400), question, *self.buttons],
            [token("确认结束回合？"), full_title, *self.buttons],
        ):
            with self.subTest(frame=frame):
                self.assertIsNone(effect_dialog(frame, self.profile, self.shape, (name,)))

    def test_named_no43_alias_and_ambiguous_yes_are_distinct(self):
        names = {11076: "编号43 魂魄傀儡鬼 灵魂人偶"}
        args = (self.profile, self.shape, names, {"manipulator": "no43"})
        state = {"chainPending": False, "cards": [{"instanceId": "no43", "cardId": 11076}]}
        self.assertEqual(observe_window(state, self.buttons[:1], *args)["kind"], "unknown-prompt")
        for name in prompt_names(11076, names):
            frame = [token(f"是否发动{name}的效果？"), *self.buttons]
            self.assertEqual(observe_window(state, frame, *args),
                             {"kind": "named-effect", "sourceInstanceId": "no43", "effect": "manipulatorBurn"})
            self.assertEqual(observe_window(state, [*frame, token("CHAIN 10")], *args)["kind"], "chain-or-unknown")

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
                 "interrupted": False, "duelWindow": {"kind": "named-effect", "sourceInstanceId": "wok",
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
        self.assertEqual(calibration_issue(self.profile), "")

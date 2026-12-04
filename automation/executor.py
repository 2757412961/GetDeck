import copy
import re
import time

import cv2
import numpy as np

from .config import crop, pixels
from .duel_rules import (ACTIVATION_PROMPT, CHAIN_LABEL, activation_buttons, activation_card_id, in_dialog,
                         observe_window, selection_visible, unique_button)
from .vision import normalize, overlap


def center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


class Executor:
    """Guarded UI actions: every button or card selection needs current visual evidence."""
    def __init__(self, window, vision, tracker, profile):
        self.window, self.vision, self.tracker, self.profile = window, vision, tracker, profile
        self.geometry = None
        self.prepared = None
        self.deadline = None
        self.trace = []

    def frame(self):
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise TimeoutError("UI action timed out")
        self.window.guard(self.geometry)
        return self.window.capture()

    def click(self, point, label):
        self.window.click(point, self.geometry)
        self.trace.append({"input": "click", "point": list(point), "reason": label})
        time.sleep(0.25)

    def button(self, key, timeout=6, optional=False, *, purpose=None):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frame = self.frame()
            tokens = self.vision.texts(frame)
            if any(ACTIVATION_PROMPT.search(normalize(token["text"])) for token in tokens):
                raise RuntimeError("出现新的发动提示，停止当前动作")
            item = (unique_button(tokens, self.profile["menu"][key])
                    if purpose is None or selection_visible(tokens, self.profile, frame.shape, purpose) else None)
            if item:
                self.click(center(item["box"]), f"OCR button: {key}")
                return True
            time.sleep(0.15)
        if optional:
            return False
        raise RuntimeError(f"Expected UI button not found: {key}")

    def select_card(self, card_id, purpose, timeout=6, optional=False, exclude=()):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frame = self.frame()
            tokens = self.vision.texts(frame)
            if any(ACTIVATION_PROMPT.search(normalize(token["text"])) for token in tokens):
                raise RuntimeError("选卡期间出现新的发动提示")
            box = None
            if selection_visible(tokens, self.profile, frame.shape, purpose):
                box = self.vision.card_in_dialog(frame, card_id, exclude=exclude)
            if box:
                self.click(center(box), f"Recognized card selection: {card_id}")
                return box
            time.sleep(0.15)
        if optional:
            return None
        raise RuntimeError(f"Expected selection card not recognized: {card_id}")

    def _action_frame(self, state, prompt_card_id=None):
        image = self.frame()
        tokens = self.vision.texts(image)
        hud = self.vision.hud(image, tokens)
        if (hud.get("chainPending") is not False or hud.get("winner")
                or any(CHAIN_LABEL.search(t["text"]) for t in tokens)
                or any(hud.get(key) != state[key] for key in ("turnNumber", "turnPlayer", "phase"))):
            raise RuntimeError("回合、阶段或连锁状态已变化，停止当前动作")
        if prompt_card_id is not None:
            choices = activation_buttons(tokens, self.profile, image.shape)
            if choices is None or activation_card_id(self.vision.activation_cards(image)) != prompt_card_id:
                raise RuntimeError("发动提示的来源卡图已变化或无法确认")
            return image, tokens, choices
        window = observe_window(hud, tokens, self.profile, image.shape)
        if window["kind"] != "no-visible-prompt":
            raise RuntimeError("菜单核验时出现其他提示，停止当前动作")
        return image, tokens, None

    def probe(self, action, state):
        """Open a source/menu and verify availability without dispatching a game action."""
        self.geometry = self.window.guard()
        self.deadline = time.monotonic() + self.profile["maxActionSeconds"]
        self.prepared = None
        kind = action["kind"]
        prompt_card_id = None
        if state.get("promptPending"):
            key = "no" if kind == "declineEffect" else "yes"
            source = self.tracker.card(action["cardInstanceId"])
            prompt_card_id = source["cardId"]
            _, tokens, choices = self._action_frame(state, prompt_card_id)
        elif kind == "endTurn":
            self._action_frame(state)
            point = self.profile["points"]["phaseButton"]
            self.click((point[0] * self.geometry[2], point[1] * self.geometry[3]), "Open phase selector")
            key = "endTurn"
        else:
            fresh, _, _ = self._action_frame(state)
            instance = action.get("cardInstanceId")
            if self.tracker.card(instance)["zone"] == "extra":
                p = self.profile["points"]["extraDeck"]
                self.click((p[0] * self.geometry[2], p[1] * self.geometry[3]), "Open extra deck")
                self.select_card(self.tracker.card(instance)["cardId"], "extra-deck")
            else:
                source = self.tracker.card(instance)
                if source["zone"] not in ("hand", "monster", "spell"):
                    raise RuntimeError("Graveyard/material effects require a verified named effect prompt")
                box = self.tracker.positions.get(instance)
                if box is None:
                    raise RuntimeError("Source card has no current screen position")
                if source["zone"] == "spell" and source.get("faceUp") is False:
                    if not any(overlap(box, d["box"]) > 0.4 for d in self.vision.detector.detect(fresh)):
                        raise RuntimeError("Tracked face-down card is no longer visible")
                elif self.vision.recognizer.identify(fresh, box)["cardId"] != source["cardId"]:
                    raise RuntimeError("Source identity changed since observation")
                self.click(center(box), "Open recognized source card")
            key = {"specialSummon": "specialSummon", "normalSummon": "normalSummon",
                   "xyzSummon": "specialSummon", "setSpell": "setSpell"}.get(kind, "activate")
        if prompt_card_id is None:
            _, tokens, choices = self._action_frame(state)
        item = choices[key] if choices else unique_button(tokens, self.profile["menu"][key])
        if not item:
            raise RuntimeError(f"Cannot verify legal action in current UI: {key}")
        self.prepared = {"action": copy.deepcopy(action), "button": item, "key": key,
                         "state": {k: state[k] for k in ("turnNumber", "turnPlayer", "phase")},
                         "promptCardId": prompt_card_id}
        return True

    def _field_selection(self, instance, purpose, optional=False):
        frame = self.frame()
        tokens = self.vision.texts(frame)
        if any(ACTIVATION_PROMPT.search(normalize(token["text"])) for token in tokens):
            raise RuntimeError("选卡期间出现新的发动提示")
        if not selection_visible(tokens, self.profile, frame.shape, purpose):
            if optional:
                return False
            raise RuntimeError("Expected field-selection prompt is absent")
        box = self.tracker.positions.get(instance)
        if box is None:
            raise RuntimeError("Target card position is unknown")
        if self.vision.recognizer.identify(frame, box)["cardId"] != self.tracker.card(instance)["cardId"]:
            raise RuntimeError("选卡目标身份已变化或无法确认")
        self.click(center(box), "Select recognized field target")
        return True

    def _zone(self, region="selfMonster", optional=False):
        image = self.frame()
        tokens = self.vision.texts(image)
        if any(ACTIVATION_PROMPT.search(normalize(token["text"])) for token in tokens):
            raise RuntimeError("选择落点期间出现新的发动提示")
        if not selection_visible(tokens, self.profile, image.shape, "placement"):
            if optional:
                return None
            raise RuntimeError("未确认当前界面正在选择落点")
        l, t, r, b = pixels(self.profile["regions"][region], image.shape)
        # Use current occupancy evidence and a visible highlight at a fitted or edited slot.
        cells = self.profile.get("slots", {}).get(region, [])
        positions = [(c["center"][0] * image.shape[1], c["center"][1] * image.shape[0]) for c in cells]
        visible = ([detection["box"] for detection in self.vision.detector.detect(image)] if positions else [])
        for x, y in positions:
            if any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for box in visible):
                continue
            if any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for instance, box in self.tracker.positions.items()
                   if self.tracker.card(instance)["zone"] == ("monster" if region == "selfMonster" else "spell")):
                continue
            patch = image[max(t, round(y - 14)):min(b, round(y + 14)), max(l, round(x - 20)):min(r, round(x + 20))]
            if not patch.size:
                continue
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, (18, 100, 140), (90, 255, 255))
            if np.mean(mask > 0) >= 0.15:
                self.click((x, y), "Visibly highlighted empty placement zone")
                return [x - (r - l) / 12, t, x + (r - l) / 12, b]
        if optional:
            return None
        raise RuntimeError("No calibrated, visibly highlighted empty placement zone")

    def execute(self, action):
        prepared, self.prepared = self.prepared, None
        if not prepared or prepared["action"] != action:
            raise RuntimeError("Action was not visually prepared")
        _, tokens, choices = self._action_frame(prepared["state"], prepared["promptCardId"])
        key = prepared["key"]
        item = choices[key] if choices else unique_button(tokens, self.profile["menu"][key])
        if item is None or overlap(item["box"], prepared["button"]["box"]) < 0.5:
            raise RuntimeError("Prepared action button disappeared or moved")
        self.click(center(item["box"]), "Execute verified action")
        evidence = {}
        kind, effect = action["kind"], action.get("effect")
        if kind == "declineEffect":
            frame = self.frame()
            tokens = self.vision.texts(frame)
            hud = self.vision.hud(frame, tokens)
            evidence["declined"] = (all(hud.get(key) == value for key, value in prepared["state"].items())
                                    and observe_window(hud, tokens, self.profile, frame.shape)["kind"] == "no-visible-prompt")
        elif kind == "endTurn":
            # A subsequent prompt can give either player a response before the turn changes.
            return evidence
        elif kind in ("specialSummon", "normalSummon", "setSpell"):
            if kind == "specialSummon":
                self.button("attackPosition", timeout=1, optional=True)
            box = self._zone("selfSpell" if kind == "setSpell" else "selfMonster")
            if kind == "setSpell": evidence["setBox"] = box
        elif kind == "xyzSummon":
            chosen = []
            for instance in action["materialInstanceIds"]:
                box = self.select_card(self.tracker.card(instance)["cardId"], "material", optional=True, timeout=2, exclude=chosen)
                if box: chosen.append(box)
                else: self._field_selection(instance, "material")
            self.button("confirm", timeout=1, optional=True, purpose="material")
            self.button("attackPosition", timeout=1, optional=True)
            self._zone()
        elif kind == "activateSpell" and "summonInstanceId" in action:
            self._field_selection(action["targetInstanceId"], "target", optional=True)
            self.select_card(self.tracker.card(action["summonInstanceId"])["cardId"], "summon", optional=True, timeout=2)
            self.button("confirm", timeout=1, optional=True, purpose="summon")
            self.button("attackPosition", timeout=1, optional=True)
            self._zone(optional=True)
        elif effect == "dragonarSummon":
            chosen = []
            for instance in action["detachInstanceIds"]:
                chosen.append(self.select_card(self.tracker.card(instance)["cardId"], "material", exclude=chosen))
            self.button("confirm", timeout=1, optional=True, purpose="material")
            self.select_card(self.tracker.card(action["summonInstanceId"])["cardId"], "summon")
            self.button("confirm", timeout=1, optional=True, purpose="summon")
            self.button("attackPosition", timeout=1, optional=True)
            self._zone()
        elif effect == "ascendedSearch":
            self.select_card(action["searchCardId"], "search")
            self.button("confirm", timeout=1, optional=True, purpose="search")
        elif effect == "attachUtopiforce":
            self._field_selection(action["targetInstanceId"], "target", optional=True)
            self.button("confirm", timeout=1, optional=True, purpose="target")
            time.sleep(0.5)
            # Inspect materials explicitly; a closed prompt alone does not prove attachment.
            target_id = action["targetInstanceId"]
            box = self.tracker.positions[target_id]
            frame = self.frame()
            tokens = self.vision.texts(frame)
            hud = self.vision.hud(frame, tokens)
            if (observe_window(hud, tokens, self.profile, frame.shape)["kind"] != "no-visible-prompt"
                    or self.vision.recognizer.identify(frame, box)["cardId"] != self.tracker.card(target_id)["cardId"]):
                raise RuntimeError("无法在当前窗口核验待查看的超量怪兽")
            self.click(center(box), "Inspect XYZ materials")
            self.button("materials")
            cid = self.tracker.card(action["cardInstanceId"])["cardId"]
            frame = self.frame()
            panel = in_dialog(self.vision.texts(frame), self.profile, frame.shape)
            if (not unique_button(panel, self.profile["menu"]["closeMaterials"])
                    or not any(re.search(r"超量素材|エクシーズ素材|xyzmaterials", normalize(t["text"]), re.I) for t in panel)):
                raise RuntimeError("无法确认当前打开的是超量素材列表")
            excluded = [pixels(self.profile["regions"][key], frame.shape) for key in ("selfGrave", "selfBanished")]
            if self.vision.card_in_dialog(frame, cid, exclude=excluded) is None:
                raise RuntimeError("Attached material could not be visually verified")
            evidence["materialVerified"] = action["cardInstanceId"]
            self.button("closeMaterials")
        elif effect == "numeronBoost":
            self.select_card(self.tracker.card(action["detachInstanceIds"][0])["cardId"], "material", optional=True, timeout=1)
            self.button("confirm", timeout=1, optional=True, purpose="material")
            time.sleep(1)
            source_box = self.tracker.positions[action["cardInstanceId"]]
            region = self.frame()
            h, w = region.shape[:2]
            x1, y1, x2, y2 = map(round, source_box)
            tokens = self.vision.ocr.read(region[max(0, y1):min(h, y2 + 45), max(0, x1 - 25):min(w, x2 + 25)])
            values = [int(m[1]) for t in tokens if (m := re.search(r"(\d{4,6})\s*[/／]", t["text"]))]
            if len(set(values)) != 1:
                raise RuntimeError("Numeron Dragon ATK could not be read reliably")
            evidence["observedAtk"] = values[0]
        elif kind == "activateSpell" and "tributeInstanceId" in action:
            self._field_selection(action["tributeInstanceId"], "tribute")
            self.button("atk", purpose="stat")
            self.button("confirm", timeout=1, optional=True, purpose="stat")
            # Confirm the actual No.43 thumbnail in the resulting activation prompt.
            while True:
                frame = self.frame()
                tokens = self.vision.texts(frame)
                if any(int(m[1]) > 1 for t in tokens if (m := CHAIN_LABEL.search(t["text"]))):
                    raise RuntimeError("Unexpected chain while resolving Wok")
                if (activation_buttons(tokens, self.profile, frame.shape)
                        and activation_card_id(self.vision.activation_cards(frame)) == 11076):
                    break
                time.sleep(0.15)
            evidence["namedTrigger"] = "manipulatorBurn"
        elif effect != "manipulatorBurn":
            raise RuntimeError(f"Unimplemented semantic action: {action}")
        return evidence

import re
import time

import cv2
import numpy as np

from .config import crop, pixels
from .vision import find_text, normalize, overlap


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

    def button(self, key, timeout=6, optional=False):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frame = self.frame()
            item = find_text(self.vision.texts(frame), self.profile["menu"][key])
            if item:
                self.click(center(item["box"]), f"OCR button: {key}")
                return True
            time.sleep(0.15)
        if optional:
            return False
        raise RuntimeError(f"Expected UI button not found: {key}")

    def select_card(self, card_id, timeout=6, optional=False, exclude=()):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frame = self.frame()
            box = self.vision.card_in_dialog(frame, card_id, self.tracker.names[card_id], exclude=exclude)
            if box:
                self.click(center(box), f"Recognized card selection: {card_id}")
                return box
            time.sleep(0.15)
        if optional:
            return None
        raise RuntimeError(f"Expected selection card not recognized: {card_id}")

    def optional_prompt(self, state, step, bindings):
        """A yes/no prompt is only named when its source card is visible in OCR text."""
        from .tracker import EFFECT_SOURCE
        expected = EFFECT_SOURCE.get(step)
        frame = self.frame()
        tokens = self.vision.texts(frame)
        yes = find_text(tokens, self.profile["menu"]["yes"])
        no = find_text(tokens, self.profile["menu"]["no"])
        if not yes or not no or not expected or not bindings:
            return False
        key, effect = expected
        source = bindings[key]
        name = self.tracker.names[self.tracker.card(source)["cardId"]]
        # Require a distinctive name suffix, not generic '是否发动'.
        name_tail = normalize(name)[-5:]
        if not any(name_tail in normalize(t["text"]) for t in tokens):
            return False
        state.update(promptPending=True, prompt={"sourceInstanceId": source, "effect": effect})
        state["responseWindow"] = True
        return True

    def probe(self, action, state):
        """Open a source/menu and verify availability without dispatching a game action."""
        self.geometry = self.window.guard()
        self.deadline = time.monotonic() + self.profile["maxActionSeconds"]
        self.prepared = None
        kind = action["kind"]
        if state.get("promptPending"):
            key = "no" if kind == "declineEffect" else "yes"
        elif kind == "endTurn":
            point = self.profile["points"]["phaseButton"]
            self.click((point[0] * self.geometry[2], point[1] * self.geometry[3]), "Open phase selector")
            key = "endTurn"
        else:
            instance = action.get("cardInstanceId")
            if self.tracker.card(instance)["zone"] == "extra":
                p = self.profile["points"]["extraDeck"]
                self.click((p[0] * self.geometry[2], p[1] * self.geometry[3]), "Open extra deck")
                self.select_card(self.tracker.card(instance)["cardId"])
            else:
                source = self.tracker.card(instance)
                if source["zone"] not in ("hand", "monster", "spell"):
                    raise RuntimeError("Graveyard/material effects require a verified named effect prompt")
                box = self.tracker.positions.get(instance)
                if box is None:
                    raise RuntimeError("Source card has no current screen position")
                fresh = self.frame()
                if source["zone"] == "spell" and source.get("faceUp") is False:
                    if not any(overlap(box, d["box"]) > 0.4 for d in self.vision.detector.detect(fresh)):
                        raise RuntimeError("Tracked face-down card is no longer visible")
                elif self.vision.recognizer.identify(fresh, box)["cardId"] != source["cardId"]:
                    raise RuntimeError("Source identity changed since observation")
                self.click(center(box), "Open recognized source card")
            key = {"specialSummon": "specialSummon", "normalSummon": "normalSummon",
                   "xyzSummon": "specialSummon", "setSpell": "setSpell"}.get(kind, "activate")
        item = find_text(self.vision.texts(self.frame()), self.profile["menu"][key])
        if not item:
            raise RuntimeError(f"Cannot verify legal action in current UI: {key}")
        self.prepared = {"actionId": action["id"], "button": item, "key": key}
        return True

    def _field_selection(self, instance, optional=False):
        tokens = self.vision.texts(self.frame())
        if not any(re.search(r"选择|選擇|选取|選択", t["text"]) for t in tokens):
            if optional:
                return False
            raise RuntimeError("Expected field-selection prompt is absent")
        box = self.tracker.positions.get(instance)
        if box is None:
            raise RuntimeError("Target card position is unknown")
        self.click(center(box), "Select recognized field target")
        return True

    def _zone(self, region="selfMonster", optional=False):
        image = self.frame()
        l, t, r, b = pixels(self.profile["regions"][region], image.shape)
        # Choose only an empty, visibly highlighted legal placement zone.
        cells = self.profile.get("slots", {}).get(region, [])
        positions = [(c["center"][0] * image.shape[1], c["center"][1] * image.shape[0]) for c in cells]
        if not positions:
            positions = [(l + (i + 0.5) * (r - l) / 5, (t + b) / 2) for i in range(5)]
        for x, y in positions:
            if any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for instance, box in self.tracker.positions.items()
                   if self.tracker.card(instance)["zone"] == ("monster" if region == "selfMonster" else "spell")):
                continue
            patch = image[max(t, round(y - 14)):min(b, round(y + 14)), max(l, round(x - 20)):min(r, round(x + 20))]
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, (18, 100, 140), (90, 255, 255))
            if np.mean(mask > 0) >= 0.15:
                self.click((x, y), "Visibly highlighted empty placement zone")
                return [x - (r - l) / 12, t, x + (r - l) / 12, b]
        if optional:
            return None
        raise RuntimeError("No calibrated, visibly highlighted empty placement zone")

    def execute(self, action):
        if not self.prepared or self.prepared["actionId"] != action["id"]:
            raise RuntimeError("Action was not visually prepared")
        # Re-read button immediately before input; coordinates from an old frame are insufficient.
        item = find_text(self.vision.texts(self.frame()), self.profile["menu"][self.prepared["key"]])
        if item is None:
            raise RuntimeError("Prepared action button disappeared")
        self.click(center(item["box"]), "Execute verified action")
        evidence = {}
        kind, effect = action["kind"], action.get("effect")
        if kind == "declineEffect":
            evidence["declined"] = not find_text(self.vision.texts(self.frame()), self.profile["menu"]["no"])
        elif kind == "endTurn":
            self.button("yes", timeout=1, optional=True)
        elif kind in ("specialSummon", "normalSummon", "setSpell"):
            self.button("attackPosition", timeout=1, optional=True)
            box = self._zone("selfSpell" if kind == "setSpell" else "selfMonster")
            if kind == "setSpell": evidence["setBox"] = box
        elif kind == "xyzSummon":
            chosen = []
            for instance in action["materialInstanceIds"]:
                box = self.select_card(self.tracker.card(instance)["cardId"], optional=True, timeout=2, exclude=chosen)
                if box: chosen.append(box)
                else: self._field_selection(instance)
            self.button("confirm", timeout=1, optional=True)
            self.button("attackPosition", timeout=1, optional=True)
            self._zone()
        elif kind == "activateSpell" and "summonInstanceId" in action:
            self._field_selection(action["targetInstanceId"], optional=True)
            self.select_card(self.tracker.card(action["summonInstanceId"])["cardId"], optional=True, timeout=2)
            self.button("confirm", timeout=1, optional=True)
        elif effect == "dragonarSummon":
            chosen = []
            for instance in action["detachInstanceIds"]:
                chosen.append(self.select_card(self.tracker.card(instance)["cardId"], exclude=chosen))
            self.button("confirm", timeout=1, optional=True)
            self.select_card(self.tracker.card(action["summonInstanceId"])["cardId"])
            self.button("confirm", timeout=1, optional=True)
            self.button("attackPosition", timeout=1, optional=True)
            self._zone()
        elif effect == "ascendedSearch":
            self.select_card(action["searchCardId"])
            self.button("confirm", timeout=1, optional=True)
        elif effect == "attachUtopiforce":
            self._field_selection(action["targetInstanceId"], optional=True)
            self.button("confirm", timeout=1, optional=True)
            time.sleep(0.5)
            # Inspect materials explicitly; a closed prompt alone does not prove attachment.
            self.click(center(self.tracker.positions[action["targetInstanceId"]]), "Inspect XYZ materials")
            self.button("materials")
            cid = self.tracker.card(action["cardInstanceId"])["cardId"]
            if self.vision.card_in_dialog(self.frame(), cid, self.tracker.names[cid]) is None:
                raise RuntimeError("Attached material could not be visually verified")
            evidence["materialVerified"] = action["cardInstanceId"]
            self.button("no")
        elif effect == "numeronBoost":
            self.select_card(self.tracker.card(action["detachInstanceIds"][0])["cardId"], optional=True, timeout=1)
            self.button("confirm", timeout=1, optional=True)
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
            self._field_selection(action["tributeInstanceId"])
            self.button("atk")
            self.button("confirm", timeout=1, optional=True)
            # Require the resulting named burn prompt; absence of chain text alone proves nothing.
            source_name = normalize(self.tracker.names[11076])[-5:]
            while True:
                tokens = self.vision.texts(self.frame())
                if any(re.search(r"CHAIN\s*[2-9]|连锁\s*[2-9]|連鎖\s*[2-9]", t["text"], re.I) for t in tokens):
                    raise RuntimeError("Unexpected chain while resolving Wok")
                if find_text(tokens, self.profile["menu"]["yes"]) and any(source_name in normalize(t["text"]) for t in tokens):
                    break
                time.sleep(0.15)
            evidence["resolvedAtChain1"] = True
        elif effect != "manipulatorBurn":
            raise RuntimeError(f"Unimplemented semantic action: {action}")
        return evidence

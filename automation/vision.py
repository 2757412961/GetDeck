import base64
import json
import re

import cv2
import numpy as np

from .bridge import NodeBridge
from .board import PublicBoard
from .config import ROOT, crop, pixels, classify_zone


def normalize(text):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", text).casefold()


def overlap(a, b):
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return area / max(1, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - area)


class Detector:
    def __init__(self, model=None):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(model or ROOT / "public/best.onnx"), options, providers=["CPUExecutionProvider"])

    def detect(self, image):
        h, w = image.shape[:2]
        size = 1280
        scale = min(size / w, size / h)
        nw, nh = round(w * scale), round(h * scale)
        px, py = (size - nw) // 2, (size - nh) // 2
        padded = np.full((size, size, 3), 128, dtype=np.uint8)
        padded[py:py + nh, px:px + nw] = cv2.resize(image, (nw, nh))
        tensor = np.ascontiguousarray(padded[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255
        output = self.session.run(None, {self.session.get_inputs()[0].name: tensor})[0][0]
        if output.shape[0] < output.shape[1]:
            output = output.T
        boxes = []
        for row in output:
            score = float(max(row[4:]))
            if score < 0.7:
                continue
            cx, cy, bw, bh = map(float, row[:4])
            box = [max(0, (cx - bw / 2 - px) / scale), max(0, (cy - bh / 2 - py) / scale),
                   min(w, (cx + bw / 2 - px) / scale), min(h, (cy + bh / 2 - py) / scale)]
            if box[2] - box[0] > 12 and box[3] - box[1] > 16:
                boxes.append({"box": box, "confidence": score, "method": "yolo"})
        result = []
        for candidate in sorted(boxes, key=lambda b: -b["confidence"]):
            if all(overlap(candidate["box"], kept["box"]) < 0.5 for kept in result):
                result.append(candidate)
        return result


class CardRecognizer:
    def __init__(self, profile):
        self.profile = profile
        self.bridge = NodeBridge("strategy/vision-bridge.mjs")

    def identify(self, image, box, rotations=(0,)):
        views = [(image, box, 0)]
        x1, y1, x2, y2 = box
        # A duel card is often foreshortened or clipped by the bottom edge of the screenshot.
        for factor in (0.85, 0.92, 1.08, 1.18):
            views.append((image, [x1, y1, x2, y1 + (y2 - y1) * factor], 0))
        for quad in card_quads(image, box):
            destination = np.float32([[0, 0], [129, 0], [129, 185], [0, 185]])
            transform = cv2.getPerspectiveTransform(np.float32(quad), destination)
            corrected = cv2.warpPerspective(image, transform, (130, 186))
            views.append((corrected, [0, 0, 130, 186], 0))
        roi = image[max(0, round(y1)):min(image.shape[0], round(y2)), max(0, round(x1)):min(image.shape[1], round(x2))]
        if roi.size:
            codes = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
            for angle in dict.fromkeys(rotations):
                if angle == 0:
                    continue
                rotated = cv2.rotate(roi, codes[angle])
                rh, rw = rotated.shape[:2]
                for factor in (1, 0.85, 0.92, 1.08, 1.18):
                    views.append((rotated, [0, 0, rw, rh * factor], angle))
        queries = []
        orientations = []
        for view, bounds, angle in views:
            samples = self._queries(view, bounds)
            queries.extend(samples)
            orientations.extend([angle] * len(samples))
        if not queries:
            return {"cardId": None, "candidates": []}
        responses = self.bridge.request({"crops": queries})["matches"]
        # Collapse repeated geometries of the same card before applying the ambiguity margin.
        best = {}
        for response, angle in zip(responses, orientations):
            for match in response["matches"]:
                if match["id"] not in best or match["distance"] < best[match["id"]]["distance"]:
                    best[match["id"]] = {**match, "rotation": angle}
        ranked = sorted(best.values(), key=lambda m: m["distance"])[:3]
        accepted = len(ranked) >= 2 and ranked[0]["distance"] <= self.profile["maxHashDistance"] \
            and ranked[1]["distance"] - ranked[0]["distance"] >= self.profile["minHashMargin"]
        return {"cardId": int(ranked[0]["id"]) if accepted else None,
                "name": ranked[0]["name"] if accepted else None,
                "rotation": ranked[0]["rotation"] if accepted else None, "candidates": ranked}

    def _queries(self, image, box):
        h, w = image.shape[:2]
        queries = []
        for dx, dy in [(0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)]:
            x1, y1, x2, y2 = box
            for kind, fractions in [("standard", (16 / 130, 34 / 186, 114 / 130, 131 / 186)),
                                    ("pendulum", (26 / 405, 106 / 591, 379 / 405, 367 / 591))]:
                l, t, r, b = fractions
                left, top = max(0, round(x1 + dx + (x2 - x1) * l)), max(0, round(y1 + dy + (y2 - y1) * t))
                right, bottom = min(w, round(x1 + dx + (x2 - x1) * r)), min(h, round(y1 + dy + (y2 - y1) * b))
                art = image[top:bottom, left:right]
                if not art.size:
                    continue
                rgba = cv2.cvtColor(cv2.resize(art, (128, 128), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGBA)
                queries.append({"rgba": base64.b64encode(rgba.tobytes()).decode(), "type": kind})
        return queries

    def close(self):
        self.bridge.close()


def card_quads(image, box):
    """Find a visible top border and extrapolate card corners; keep the original view as fallback."""
    x1, y1, x2, y2 = map(round, box)
    x1, y1 = max(0, x1 - 3), max(0, y1 - 3)
    x2, y2 = min(image.shape[1], x2 + 3), min(image.shape[0], y2 + 3)
    roi = image[y1:y2, x1:x2]
    if roi.size == 0:
        return []
    edges = cv2.Canny(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 50, 140)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, threshold=10,
                            minLineLength=max(20, round((x2 - x1) * 0.45)), maxLineGap=12)
    candidates = []
    if lines is None:
        return candidates
    for line in sorted(lines.reshape(-1, 4).tolist(), key=lambda v: (v[1] + v[3]) / 2):
        ax, ay, bx, by = line
        if ax > bx: ax, ay, bx, by = bx, by, ax, ay
        if max(ay, by) > (y2 - y1) * 0.25 or abs(by - ay) > 0.25 * (bx - ax):
            continue
        dx, dy = bx - ax, by - ay
        down = np.array([-dy, dx], dtype=np.float32) * (186 / 130)
        a, b = np.array([ax + x1, ay + y1]), np.array([bx + x1, by + y1])
        candidates.append([a.tolist(), b.tolist(), (b + down).tolist(), (a + down).tolist()])
        if len(candidates) == 3: break
    return candidates


class OCR:
    def __init__(self, min_score=0.85):
        from rapidocr import RapidOCR
        self.engine = RapidOCR()
        self.min_score = min_score

    def read(self, image, offset=(0, 0)):
        output = self.engine(image)
        if output.txts is None:
            return []
        return [{"text": text, "score": float(score),
                 "box": [float(min(p[0] for p in box)) + offset[0], float(min(p[1] for p in box)) + offset[1],
                         float(max(p[0] for p in box)) + offset[0], float(max(p[1] for p in box)) + offset[1]]}
                for box, text, score in zip(output.boxes, output.txts, output.scores) if score >= self.min_score]


def find_text(tokens, labels, exact=True):
    wanted = [normalize(label) for label in labels]
    matches = [t for t in tokens if any(normalize(t["text"]) == label if exact else label in normalize(t["text"]) for label in wanted)]
    return max(matches, key=lambda t: t["score"], default=None)


class Vision:
    def __init__(self, profile, use_ocr=True):
        self.profile = profile
        self.detector = Detector()
        self.recognizer = CardRecognizer(profile)
        try:
            self.ocr = OCR(profile["minOcrScore"]) if use_ocr else None
        except BaseException:
            self.recognizer.close()
            raise
        self.previous = None
        self.public_board = PublicBoard()

    def texts(self, image, region=None):
        if not self.ocr:
            return []
        if region is None:
            return self.ocr.read(image)
        rect = self.profile["regions"][region]
        x, y, _, _ = pixels(rect, image.shape)
        return self.ocr.read(crop(image, rect), (x, y))

    def analyze(self, image):
        from .duel_rules import activation_buttons

        tokens = self.texts(image)
        prompt = activation_buttons(tokens, self.profile, image.shape)
        prompt_cards = self.activation_cards(image) if prompt else []
        detections = self.detector.detect(image)
        # Both sides need magnified detection; enemy artwork may face the other player.
        regions = ("hand", "selfMonster", "selfSpell", "selfField", "opponentMonster", "opponentSpell",
                   "opponentField", "extraMonsterLeft", "extraMonsterRight")
        for key in regions:
            rect = self.profile["regions"][key]
            x, y, _, _ = pixels(rect, image.shape)
            panel = crop(image, rect)
            for angle in ((0, 180) if key.startswith("opponent") else (0,)):
                view = cv2.rotate(panel, cv2.ROTATE_180) if angle else panel
                for item in self.detector.detect(view):
                    b = item["box"]
                    if angle:
                        ph, pw = panel.shape[:2]
                        b = [pw - b[2], ph - b[3], pw - b[0], ph - b[1]]
                    item["box"] = [b[0] + x, b[1] + y, b[2] + x, b[3] + y]
                    if classify_zone(item["box"], image.shape, self.profile)["region"] != key:
                        continue
                    if all(overlap(item["box"], d["box"]) < 0.5 for d in detections):
                        detections.append(item)
        # Do not treat a dialog thumbnail as a card on the board.
        detections = [item for item in detections if not any(overlap(item["box"], card["box"]) >= 0.3 for card in prompt_cards)]
        for item in detections:
            item.update(classify_zone(item["box"], image.shape, self.profile))
            rotations = [0]
            if item["zone"] in ("monster", "spell", "field", "grave", "banished"):
                rotations.append(180)
                b = item["box"]
                if b[2] - b[0] > b[3] - b[1]:
                    rotations.extend([90, 270])
            item.update(self.recognizer.identify(image, item["box"], rotations=rotations))
        thumb = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (160, 90))
        difference = float(np.mean(cv2.absdiff(thumb, self.previous))) if self.previous is not None else None
        self.previous = thumb
        result = {"size": [image.shape[1], image.shape[0]], "cards": detections, "texts": tokens, "promptCards": prompt_cards,
                  "stable": difference is not None and difference < self.profile["stableDifference"], "difference": difference,
                  "hud": self.hud(image, tokens)}
        result["publicField"] = self.public_board.observe(result)
        return result

    def hud(self, image, tokens):
        def regional(key):
            l, t, r, b = pixels(self.profile["regions"][key], image.shape)
            return [token for token in tokens if l <= (token["box"][0] + token["box"][2]) / 2 <= r
                    and t <= (token["box"][1] + token["box"][3]) / 2 <= b]
        def lp(key):
            numbers = [int(normalize(t["text"]).removeprefix("lp")) for t in regional(key)
                       if re.fullmatch(r"(?:lp)?\d{1,6}", normalize(t["text"]))]
            return numbers[0] if len(numbers) == 1 else None
        phase_text = " ".join(t["text"] for t in regional("phase"))
        phase = None
        for pattern, value in [(r"main\s*1|主要阶段\s*1|主要階段\s*1", "main1"),
                               (r"main\s*2|主要阶段\s*2|主要階段\s*2", "main2"),
                               (r"standby|准备|準備", "standby"), (r"draw|抽卡|抽牌", "draw"),
                               (r"end|结束|結束", "end"), (r"battle|战斗|戰鬥", "battle")]:
            if re.search(pattern, phase_text, re.I):
                phase = value; break
        turn = re.search(r"(?:turn\s*|第\s*)(\d+)", phase_text, re.I)
        phase_image = crop(image, self.profile["regions"]["phase"])
        hsv = cv2.cvtColor(phase_image, cv2.COLOR_BGR2HSV)
        blue = int(np.count_nonzero(cv2.inRange(hsv, (90, 100, 80), (135, 255, 255))))
        red = int(np.count_nonzero(cv2.inRange(hsv, (0, 100, 80), (12, 255, 255)))) + int(np.count_nonzero(cv2.inRange(hsv, (165, 100, 80), (179, 255, 255))))
        color = ("blue" if blue > red else "red") if max(blue, red) > 100 and max(blue, red) > 1.5 * min(blue, red) else None
        all_text = " ".join(t["text"] for t in tokens)
        labels = {normalize(t["text"]) for t in tokens}
        win = bool(labels & {"victory", "胜利", "勝利"})
        loss = bool(labels & {"defeat", "败北", "敗北"})
        winner = ("self" if win else "opponent") if win != loss else None
        return {"selfLp": lp("selfLp"), "opponentLp": lp("opponentLp"), "phase": phase,
                "turnNumber": int(turn[1]) if turn else None,
                "turnPlayer": None if color is None else "self" if color == self.profile["selfPhaseColor"] else "opponent",
                "chainPending": bool(re.search(r"CHAIN\s*\d|连锁\s*\d|連鎖\s*\d", all_text, re.I)), "winner": winner}

    def _cards_in_region(self, image, region, exclude=()):
        left, top, right, bottom = pixels(self.profile["regions"][region], image.shape)
        panel = image[top:bottom, left:right]
        if not panel.size:
            return
        for detection in self.detector.detect(panel):
            x1, y1, x2, y2 = detection["box"]
            box = [x1 + left, y1 + top, x2 + left, y2 + top]
            if not any(overlap(box, used) >= 0.2 for used in exclude):
                yield {**self.recognizer.identify(panel, detection["box"]), "box": box}

    def activation_cards(self, image):
        source = self.profile.get("layout", {}).get("items", {}).get("activationCard", {}).get("source")
        if source != "manual" or "activationCard" not in self.profile["regions"]:
            return []
        return list(self._cards_in_region(image, "activationCard"))

    def card_in_dialog(self, image, card_id, exclude=()):
        return next((card["box"] for card in self._cards_in_region(image, "dialog", exclude)
                     if card["cardId"] == card_id), None)

    def close(self):
        self.recognizer.close()


def write_report(image, result, output):
    from pathlib import Path
    target = Path(output); target.parent.mkdir(parents=True, exist_ok=True)
    target.with_suffix(".json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    canvas = image.copy()
    for d in result["cards"]:
        l, t, r, b = map(round, d["box"])
        color = (0, 200, 0) if d["cardId"] else (0, 120, 255)
        cv2.rectangle(canvas, (l, t), (r, b), color, 2)
        label = f"{d['region']} ID:{d['cardId'] or '?'} d:{d['candidates'][0]['distance'] if d['candidates'] else '?'}"
        cv2.putText(canvas, label, (l, max(15, t - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)
    cv2.imencode(".png", canvas)[1].tofile(str(target.with_suffix(".png")))

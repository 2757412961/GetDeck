"""Viewport-only calibration: propose a layout, retaining provenance for every region."""
import copy
import re

import cv2
import numpy as np

from .config import DEFAULT
from .grid import fit_board


def unverified_targets(profile):
    items = profile.get("layout", {}).get("items", {})
    allowed = {"extraDeck": ("manual", "edges"), "phaseButton": ("manual", "ocr", "edges"),
               "selfMonster": ("manual", "edges", "grid-fit"), "selfSpell": ("manual", "edges", "grid-fit")}
    return [key for key, sources in allowed.items() if items.get(key, {}).get("source") not in sources]


def _bounds(boxes, width, height, padding=(0.005, 0.006)):
    return [max(0, min(b[0] for b in boxes) / width - padding[0]),
            max(0, min(b[1] for b in boxes) / height - padding[1]),
            min(1, max(b[2] for b in boxes) / width + padding[0]),
            min(1, max(b[3] for b in boxes) / height + padding[1])]


def estimate_layout(image, profile, tokens=(), detections=()):
    """Pure estimator. Empty zones use the standard landscape layout, not invented detections."""
    h, w = image.shape[:2]
    if w < 320 or h < 180:
        raise ValueError("游戏区域太小，请重新框选完整游戏画面")
    result = copy.deepcopy(profile)
    result["regions"] = copy.deepcopy(DEFAULT["regions"])
    result["points"] = copy.deepcopy(DEFAULT["points"])
    result["slots"] = {}
    result.update(referenceSize=[w, h], calibrated=False)
    evidence = {key: {"source": "template", "confidence": 0.45}
                for key in (*result["regions"], *result["points"])}
    landscape = 1.4 <= w / h <= 2.5
    warnings = [] if landscape else ["当前宽高比不属于已支持的横屏布局，需要手动调整区域"]
    valid = [t for t in tokens if t.get("score", 0) >= profile["minOcrScore"]
             and len(t.get("box", [])) == 4]
    for key in ("selfLp", "opponentLp"):
        def in_corner(token):
            x1, y1, x2, y2 = token["box"]
            x, y = (x1 + x2) / (2 * w), (y1 + y2) / (2 * h)
            return x < 0.35 and y > 0.78 if key == "selfLp" else x > 0.65 and y < 0.22
        corner = [t for t in valid if in_corner(t)]
        numbers = [t for t in corner if re.fullmatch(r"(?:LP\s*)?\d{1,6}", t["text"].strip(), re.I)]
        labels = [t for t in corner if re.fullmatch(r"LP", t["text"].strip(), re.I)]
        if len(numbers) == 1:
            nearby = [t for t in labels if abs(t["box"][1] - numbers[0]["box"][1]) < h * 0.05
                      and abs(t["box"][2] - numbers[0]["box"][0]) < w * 0.15]
            result["regions"][key] = _bounds([t["box"] for t in [numbers[0], *nearby]], w, h)
            evidence[key] = {"source": "ocr", "confidence": 0.95 if nearby else 0.75}
    phase_tokens = []
    for token in valid:
        text = re.sub(r"\s+", "", token["text"]).casefold()
        x1, y1, x2, y2 = token["box"]
        if (x1 + x2) / (2 * w) > 0.65 and 0.22 < (y1 + y2) / (2 * h) < 0.72 \
                and re.fullmatch(r"turn\d+|main[12]|draw|standby|battle|end|第\d+回合|主要[阶階]段[12]|抽[卡牌](?:阶段)?|准备阶段|準備階段|结束阶段|結束階段", text):
            phase_tokens.append(token)
    if phase_tokens:
        rect = _bounds([t["box"] for t in phase_tokens], w, h, (0.025, 0.035))
        result["regions"]["phase"] = rect
        result["points"]["phaseButton"] = [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2]
        for key in ("phase", "phaseButton"):
            evidence[key] = {"source": "ocr", "confidence": 0.9}
    boxes = [d["box"] for d in detections if d.get("confidence", 0) >= 0.7
             and len(d.get("box", [])) == 4 and d["box"][2] > d["box"][0] and d["box"][3] > d["box"][1]]
    hand = [b for b in boxes if (b[1] + b[3]) / (2 * h) > 0.83
            and 0.15 < (b[0] + b[2]) / (2 * w) < 0.85]
    if hand:
        detected = _bounds(hand, w, h)
        default = result["regions"]["hand"]
        # Keep room for undetected cards and a future larger hand.
        result["regions"]["hand"] = [min(default[0], detected[0]), min(default[1], detected[1]),
                                      max(default[2], detected[2]), 1]
        evidence["hand"] = {"source": "yolo+template", "confidence": 0.7}
    for key in ("selfMonster", "opponentMonster"):
        left, top, right, bottom = DEFAULT["regions"][key]
        field = [b for b in boxes if top < (b[1] + b[3]) / (2 * h) < bottom
                 and left < (b[0] + b[2]) / (2 * w) < right]
        if len(field) < 3:
            continue
        centers = [(b[1] + b[3]) / (2 * h) for b in field]
        if max(centers) - min(centers) < 0.04:
            cy = float(np.median(centers))
            card_height = float(np.median([(b[3] - b[1]) / h for b in field]))
            if 0.07 < card_height < 0.2:
                # Never expand a main row into the shared extra zones or dedicated field-spell area.
                result["regions"][key] = [left, max(top, cy - 0.65 * card_height), right, min(bottom, cy + 0.65 * card_height)]
                evidence[key] = {"source": "yolo+template", "confidence": 0.7}
    grid = fit_board(image)
    if grid["verified"]:
        result["slots"] = grid["slots"]
        for region, cells in grid["slots"].items():
            points = [point for cell in cells for point in cell["polygon"]]
            result["regions"][region] = [max(0, min(p[0] for p in points) - 0.005), max(0, min(p[1] for p in points) - 0.012),
                                          min(1, max(p[0] for p in points) + 0.005), min(1, max(p[1] for p in points) + 0.012)]
            evidence[region] = {"source": "edges" if all(c["source"] == "edges" for c in cells) else "grid-fit", "confidence": 0.8}
    templates = [k for k, v in evidence.items() if v["source"] == "template"]
    warnings.append("模板推算区域需在预览中核对：" + ", ".join(templates))
    result["layout"] = {"method": "board-border-homography+ocr+yolo", "landscape": landscape,
                        "items": evidence, "warnings": warnings, "reviewed": False,
                        "grid": {k: v for k, v in grid.items() if k != "slots"},
                        "cardBoxes": [d["box"] for d in detections if d.get("confidence", 0) >= 0.7],
                        "requiredManual": [k for k in ("extraDeck", "phaseButton", "selfMonster", "selfSpell")
                                           if evidence[k]["source"] not in ("ocr", "edges", "grid-fit", "manual")]}
    return result


def detect_layout(image, profile):
    from .vision import OCR, Detector
    tokens, detections, errors = [], [], []
    try:
        tokens = OCR(profile["minOcrScore"]).read(image)
    except Exception as error:
        errors.append(f"OCR 定位未完成：{error}")
    try:
        detections = Detector().detect(image)
    except Exception as error:
        errors.append(f"卡片定位未完成：{error}")
    result = estimate_layout(image, profile, tokens, detections)
    result["layout"]["warnings"].extend(errors)
    return result


def _dashed(canvas, points, color):
    for a, b in zip(points, np.roll(points, -1, axis=0)):
        length = float(np.linalg.norm(b - a))
        for start in range(0, round(length), 12):
            p = a + (b - a) * start / max(length, 1)
            q = a + (b - a) * min(start + 6, length) / max(length, 1)
            cv2.line(canvas, tuple(map(round, p)), tuple(map(round, q)), color, 1, cv2.LINE_AA)


def render_layout(image, profile, show_auxiliary=False, selected_region=None):
    """Show observed borders and projected cells; coarse search ROIs are opt-in overlays."""
    from .config import pixels
    canvas = image.copy()
    items = profile.get("layout", {}).get("items", {})
    for region, cells in profile.get("slots", {}).items():
        for cell in cells:
            points = np.float32(cell["polygon"]) * [image.shape[1], image.shape[0]]
            color = (0, 220, 0) if cell["source"] == "edges" else (255, 200, 0)
            if cell["source"] == "edges":
                cv2.polylines(canvas, [np.round(points).astype(np.int32)], True, color, 2, cv2.LINE_AA)
            else:
                _dashed(canvas, points, color)
            x, y = np.mean(points, axis=0)
            label = ("S" if region.startswith("self") else "O")
            label += ("M" if region.endswith("Monster") else "T" if region.endswith("Spell") else "F") + str(cell["index"])
            if region.startswith("extraMonster"):
                label = "EL" if region.endswith("Left") else "ER"
            cv2.putText(canvas, label, (round(x) - 12, round(y)), cv2.FONT_HERSHEY_SIMPLEX, 0.38, color, 1, cv2.LINE_AA)
    hand_boxes = [b for b in profile.get("layout", {}).get("cardBoxes", []) if (b[1] + b[3]) / (2 * image.shape[0]) > 0.83]
    for index, box in enumerate(sorted(hand_boxes, key=lambda b: b[0]), 1):
        l, t, r, b = map(round, box)
        cv2.rectangle(canvas, (l, t), (r, b), (255, 100, 0), 1)
        cv2.putText(canvas, f"H{index}", (l, max(12, t - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 100, 0), 1)
    for key, rect in profile["regions"].items():
        source = items.get(key, {}).get("source", "template")
        if not show_auxiliary and key != selected_region and (key in profile.get("slots", {}) or source not in ("ocr", "manual")):
            continue
        color = (255, 220, 0) if source == "manual" else (0, 200, 0) if source != "template" else (0, 150, 255)
        l, t, r, b = pixels(rect, image.shape)
        if source in ("ocr", "manual"):
            cv2.rectangle(canvas, (l, t), (r, b), color, 2)
        else:
            _dashed(canvas, np.float32([[l, t], [r, t], [r, b], [l, b]]), (0, 150, 255))
        cv2.putText(canvas, f"{key} [{source if source in ('ocr', 'manual') else 'search ROI'}]", (l + 3, max(14, t + 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.38, color, 1)
    for key, (x, y) in profile["points"].items():
        if not show_auxiliary and key != selected_region and items.get(key, {}).get("source", "template") == "template":
            continue
        p = round(x * image.shape[1]), round(y * image.shape[0])
        cv2.drawMarker(canvas, p, (255, 0, 255), cv2.MARKER_CROSS, 14, 2)
        cv2.putText(canvas, key, (p[0] + 8, p[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 255), 1)
    return canvas

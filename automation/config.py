import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = {
    "version": 1, "calibrated": False, "referenceSize": [1920, 1080],
    "viewport": [0, 0, 1, 1], "selfPhaseColor": "blue",
    "regions": {
        "hand": [0.23, 0.80, 0.77, 1.0],
        "selfMonster": [0.20, 0.48, 0.79, 0.72],
        "selfSpell": [0.20, 0.70, 0.79, 0.86],
        "opponent": [0.20, 0.10, 0.79, 0.46],
        "phase": [0.74, 0.36, 0.89, 0.59],
        "selfLp": [0.02, 0.88, 0.23, 0.99],
        "opponentLp": [0.77, 0.01, 0.99, 0.12],
        "detail": [0, 0.05, 0.30, 0.75],
        "dialog": [0.12, 0.12, 0.89, 0.84],
    },
    "points": {"extraDeck": [0.15, 0.91], "phaseButton": [0.82, 0.47]},
    "menu": {
        "specialSummon": ["特殊召唤", "特殊召喚"],
        "normalSummon": ["召唤", "召喚", "通常召唤"],
        "activate": ["发动效果", "发动", "發動", "效果发动"],
        "setSpell": ["盖放", "覆盖", "蓋放", "放置"],
        "yes": ["是", "确定", "確認", "确认"],
        "no": ["否", "取消", "不发动"],
        "confirm": ["确定", "确认", "決定", "確認", "选择完毕"],
        "endTurn": ["结束回合", "回合结束", "結束階段", "结束阶段"],
        "attackPosition": ["攻击表示", "攻击位置", "攻擊表示"],
        "atk": ["攻击力", "攻擊力", "ATK"],
        "materials": ["素材确认", "素材確認", "查看素材", "超量素材", "素材"],
    },
    "maxHashDistance": 60, "minHashMargin": 6,
    "minOcrScore": 0.85, "frameInterval": 0.4,
    "stableDifference": 2.5, "maxActionSeconds": 45,
}


def load_profile(path=None):
    value = copy.deepcopy(DEFAULT) if path is None else json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("version") != 1:
        raise ValueError("Unsupported profile version")
    for key in DEFAULT["regions"]:
        rect = value["regions"][key]
        if len(rect) != 4 or not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1):
            raise ValueError(f"Invalid region: {key}")
    view = value["viewport"]
    if not (len(view) == 4 and 0 <= view[0] < view[2] <= 1 and 0 <= view[1] < view[3] <= 1):
        raise ValueError("Invalid viewport")
    for point in value["points"].values():
        if len(point) != 2 or any(not 0 <= x <= 1 for x in point):
            raise ValueError("Invalid control point")
    if value["selfPhaseColor"] not in ("blue", "red"):
        raise ValueError("selfPhaseColor must be blue or red")
    return value


def pixels(rect, shape):
    h, w = shape[:2]
    return tuple(round(v * (w if i % 2 == 0 else h)) for i, v in enumerate(rect))


def crop(image, rect):
    x1, y1, x2, y2 = pixels(rect, image.shape)
    return image[y1:y2, x1:x2]


def zone_at(box, shape, profile):
    x, y = (box[0] + box[2]) / (2 * shape[1]), (box[1] + box[3]) / (2 * shape[0])
    for key in ("hand", "selfSpell", "selfMonster", "opponent"):
        l, t, r, b = profile["regions"][key]
        if l <= x <= r and t <= y <= b:
            return key
    return "unknown"

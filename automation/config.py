import copy
import json
import os
import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
# Packaged resources may live in a read-only installation directory.
DATA_DIR = (Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "GetDeck"
            if getattr(sys, "frozen", False) else ROOT / "automation/local")
DEFAULT = {
    "version": 2, "calibrated": False, "referenceSize": [1920, 1080],
    "viewport": [0, 0, 1, 1], "selfPhaseColor": "blue",
    "regions": {
        "hand": [0.23, 0.80, 0.77, 1.0],
        "selfMonster": [0.27, 0.535, 0.73, 0.71],
        "selfSpell": [0.27, 0.71, 0.73, 0.85],
        "selfField": [0.18, 0.54, 0.265, 0.71],
        "selfGrave": [0.76, 0.62, 0.87, 0.74],
        "selfBanished": [0.76, 0.50, 0.87, 0.62],
        "opponentMonster": [0.27, 0.22, 0.73, 0.37],
        "opponentSpell": [0.27, 0.09, 0.73, 0.22],
        "opponentField": [0.75, 0.22, 0.84, 0.38],
        "opponentGrave": [0.14, 0.12, 0.24, 0.24],
        "opponentBanished": [0.14, 0.24, 0.24, 0.36],
        "extraMonsterLeft": [0.365, 0.37, 0.455, 0.535],
        "extraMonsterRight": [0.545, 0.37, 0.635, 0.535],
        "phase": [0.74, 0.36, 0.89, 0.59],
        "selfLp": [0.02, 0.88, 0.23, 0.99],
        "opponentLp": [0.77, 0.01, 0.99, 0.12],
        "detail": [0, 0.05, 0.30, 0.75],
        "dialog": [0.12, 0.12, 0.89, 0.84],
        "activationCard": [0.30, 0.22, 0.50, 0.52],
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
        "closeMaterials": ["关闭", "關閉", "閉じる", "Close"],
    },
    "maxHashDistance": 60, "minHashMargin": 6,
    "minOcrScore": 0.85, "frameInterval": 0.4,
    "stableDifference": 2.5, "maxActionSeconds": 45,
    "cardKnowledge": {"enabled": True},
}

REGION_META = {
    "hand": ("self", "hand"),
    "selfMonster": ("self", "monster"), "selfSpell": ("self", "spell"),
    "selfField": ("self", "field"), "selfGrave": ("self", "grave"), "selfBanished": ("self", "banished"),
    "opponentMonster": ("opponent", "monster"), "opponentSpell": ("opponent", "spell"),
    "opponentField": ("opponent", "field"), "opponentGrave": ("opponent", "grave"), "opponentBanished": ("opponent", "banished"),
    "extraMonsterLeft": (None, "monster"), "extraMonsterRight": (None, "monster"),
    "opponent": ("opponent", "unknown"),  # Legacy detection records, not a new calibration region.
}
SHARED_REGIONS = ("extraMonsterLeft", "extraMonsterRight")
FIELD_REGIONS = ("selfMonster", "selfSpell", "selfField", "opponentMonster", "opponentSpell", "opponentField", *SHARED_REGIONS)


def load_profile(path=None):
    value = copy.deepcopy(DEFAULT) if path is None else json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_profile(value)


def validate_profile(value):
    value = copy.deepcopy(value)
    value["menu"].setdefault("closeMaterials", copy.deepcopy(DEFAULT["menu"]["closeMaterials"]))
    if value.get("version") == 1:
        # New regions were never reviewed in old profiles. Preserve custom coordinates, but require review.
        value["version"] = 2
        value["regions"].pop("opponent", None)
        for key, rect in DEFAULT["regions"].items():
            value["regions"].setdefault(key, copy.deepcopy(rect))
        value["calibrated"] = False
        value["layout"] = {"reviewed": False, "items": {},
                           "warnings": ["双方场地区域已扩展，请重新校准后执行"]}
    if value.get("version") != 2:
        raise ValueError("Unsupported profile version")
    value["regions"].setdefault("activationCard", copy.deepcopy(DEFAULT["regions"]["activationCard"]))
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
    for key, cells in value.get("slots", {}).items():
        if key not in value["regions"] or not isinstance(cells, list):
            raise ValueError("Invalid fitted slots")
        for cell in cells:
            points = cell.get("polygon", [])
            center = cell.get("center", [])
            if len(points) < 4 or len(center) != 2 or any(len(p) != 2 or any(not 0 <= x <= 1 for x in p) for p in points) \
                    or any(not 0 <= x <= 1 for x in center):
                raise ValueError("Invalid fitted slot geometry")
    return value


def pixels(rect, shape):
    h, w = shape[:2]
    return tuple(round(v * (w if i % 2 == 0 else h)) for i, v in enumerate(rect))


def crop(image, rect):
    x1, y1, x2, y2 = pixels(rect, image.shape)
    return image[y1:y2, x1:x2]


def zone_at(box, shape, profile):
    x, y = (box[0] + box[2]) / (2 * shape[1]), (box[1] + box[3]) / (2 * shape[0])
    for region, cells in profile.get("slots", {}).items():
        if any(point_in_polygon(x, y, cell["polygon"]) for cell in cells):
            return region
    # Specific shared/field/pile regions take precedence over broader row rectangles.
    priority = (*SHARED_REGIONS, "selfField", "opponentField", "selfGrave", "selfBanished",
                "opponentGrave", "opponentBanished", "hand", "selfSpell", "opponentSpell", "selfMonster", "opponentMonster")
    for key in priority:
        l, t, r, b = profile["regions"][key]
        if l <= x <= r and t <= y <= b:
            return key
    return "unknown"


def classify_zone(box, shape, profile):
    region = zone_at(box, shape, profile)
    controller, zone = REGION_META.get(region, (None, "unknown"))
    slot = None
    if region in ("selfMonster", "opponentMonster", "selfSpell", "opponentSpell"):
        left, _, right, _ = profile["regions"][region]
        x = (box[0] + box[2]) / (2 * shape[1])
        slot = min(5, max(1, int((x - left) / (right - left) * 5) + 1))
        cells = profile.get("slots", {}).get(region, [])
        if cells:
            slot = min(cells, key=lambda c: abs(c["center"][0] - x))["index"]
    elif region in SHARED_REGIONS:
        slot = "left" if region == "extraMonsterLeft" else "right"
    return {"region": region, "controller": controller, "zone": zone, "slot": slot,
            "shared": region in SHARED_REGIONS}


def point_in_polygon(x, y, polygon):
    inside = False
    previous = polygon[-1]
    for current in polygon:
        ax, ay = previous; bx, by = current
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
        previous = current
    return inside

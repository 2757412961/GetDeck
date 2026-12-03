import copy
import json
from pathlib import Path

import numpy as np

from .config import load_profile, validate_profile, crop
from .layout import unverified_targets


class CalibrationModel:
    def __init__(self, profile=None):
        self.profile = validate_profile(profile) if profile is not None else load_profile()
        self.source = None

    @property
    def image(self):
        return None if self.source is None else crop(self.source, self.profile["viewport"])

    def invalidate(self):
        self.profile["calibrated"] = False
        self.profile.setdefault("layout", {"items": {}})["reviewed"] = False

    def set_source(self, image, preserve_profile=False):
        if image is None or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("请打开有效的彩色截图")
        self.source = image.copy()
        if not preserve_profile:
            self.profile = load_profile()
        size = [self.image.shape[1], self.image.shape[0]]
        if size != self.profile["referenceSize"]:
            self.invalidate()
        self.profile["referenceSize"] = size

    def set_viewport(self, rect):
        if self.source is None:
            raise ValueError("请先获取窗口画面或打开截图")
        profile = copy.deepcopy(self.profile)
        profile["viewport"] = list(rect)
        profile = validate_profile(profile)
        selected = crop(self.source, profile["viewport"])
        if selected.shape[0] < 180 or selected.shape[1] < 320:
            raise ValueError("游戏区域太小，请框选完整游戏画面")
        self.profile = profile
        self.profile.pop("slots", None)
        self.profile["layout"] = {"items": {}, "reviewed": False}
        self.profile["referenceSize"] = [self.image.shape[1], self.image.shape[0]]
        self.invalidate()

    def set_region(self, key, rect):
        profile = copy.deepcopy(self.profile)
        profile["regions"][key] = list(rect)
        self.profile = validate_profile(profile)
        self.profile.get("slots", {}).pop(key, None)
        self._manual(key)

    def set_point(self, key, point):
        if len(point) != 2 or any(not 0 <= p <= 1 for p in point):
            raise ValueError("点击点必须位于游戏画面内")
        self.profile["points"][key] = list(point)
        self._manual(key)

    def move_slot(self, change):
        profile = copy.deepcopy(self.profile)
        key = change["region"]
        cell = next(c for c in profile["slots"][key] if c["index"] == change["index"])
        cell["polygon"] = change["polygon"]
        cell["center"] = np.mean(change["polygon"], axis=0).tolist()
        cell["source"] = "manual"
        points = np.array([point for c in profile["slots"][key] for point in c["polygon"]])
        profile["regions"][key] = [float(points[:, 0].min()), float(points[:, 1].min()), float(points[:, 0].max()), float(points[:, 1].max())]
        self.profile = validate_profile(profile)
        self._manual(key)

    def _manual(self, key):
        self.invalidate()
        self.profile["layout"].setdefault("items", {})[key] = {"source": "manual", "confidence": 1.0}

    def save(self, path, reviewed):
        self.profile["calibrated"] = bool(reviewed and not unverified_targets(self.profile))
        self.profile.setdefault("layout", {"items": {}})["reviewed"] = self.profile["calibrated"]
        self.profile = validate_profile(self.profile)
        target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.profile, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.profile["calibrated"]

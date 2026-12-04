"""Run preparation shared by desktop controls and the runtime."""
import json
import time
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp

from .layout import unverified_targets
from .presentation import REGIONS


def calibration_issue(profile):
    pending = unverified_targets(profile)
    if pending:
        return "待定位：" + "、".join(REGIONS.get(key, key) for key in pending)
    if not profile.get("calibrated"):
        return "请核对点击位置并保存校准"
    slots = profile.get("slots", {})
    for key in ("selfMonster", "selfSpell"):
        row = slots.get(key, [])
        if (len(row) != 5 or len({tuple(cell.get("center", ())) for cell in row}) != 5
                or any(cell.get("source") not in ("edges", "grid-fit", "manual") for cell in row)):
            return "请定位并核对己方怪兽区及魔陷区的逐格位置"
    if profile.get("layout", {}).get("items", {}).get("activationCard", {}).get("source") != "manual":
        return "请用发动提示截图框选提示内的卡图位置并保存校准"
    return ""


def new_run_directory(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    return Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=root))

class RunReport:
    """Persist the same outcome for desktop, CLI and offline test runs."""

    def __init__(self, directory, title, execute):
        self.directory = directory
        self.started = time.monotonic()
        self.data = {"window": title, "mode": "execute" if execute else "observe",
                     "status": "ended", "confirmedSteps": [], "pendingAction": None}

    def __enter__(self):
        return self

    def record(self, event):
        decision = event.get("decision", {})
        status = decision.get("status")
        if status == "action":
            self.data["pendingAction"] = decision["action"]
        elif status == "confirmed":
            self.data["confirmedSteps"].append(decision["ruleId"])
            self.data["pendingAction"] = None
        elif status == "complete":
            self.data["status"] = "complete"
        if event.get("event") == "stopped":
            self.data.update(status="stopped", reason=event.get("reason"))

    def __exit__(self, kind, error, traceback):
        if error is not None:
            status = "stopped" if isinstance(error, (InterruptedError, KeyboardInterrupt)) else "failed"
            self.data.update(status=status, reason=str(error) or "人工中止")
        self.data["durationSeconds"] = round(time.monotonic() - self.started, 2)
        temp = self.directory / "summary.json.tmp"
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.directory / "summary.json")

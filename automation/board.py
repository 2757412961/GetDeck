"""Visible board occupancy, independent of the player's configured deck and strategy."""
import copy
import math

from .config import REGION_META, SHARED_REGIONS


class PublicBoard:
    def __init__(self):
        self.previous = []
        self.sequence = 0

    def observe(self, result):
        areas = ("hand", "monster", "spell", "field", "grave", "banished", "unknown")
        board = {side: {area: [] for area in areas} for side in ("self", "opponent")}
        board.update(shared=[], unassigned=[], coverage="detected-only")
        used, visible = set(), []
        for d in result["cards"]:
            region = d.get("region", "unknown")
            if region not in REGION_META:
                continue
            controller, zone = REGION_META[region]
            shared = region in SHARED_REGIONS
            if shared and d.get("controllerEvidence") in ("history", "ui") and d.get("controller") in ("self", "opponent"):
                controller = d["controller"]
            cid = d.get("cardId")
            # Identity is tentative for identical copies; do not carry a name through an unknown face-down detection.
            prior = [p for p in self.previous if p["instanceId"] not in used and p["region"] == region and p["cardId"] == cid]
            closest = min(prior, key=lambda p: math.dist(p["box"][:2], d["box"][:2]), default=None)
            max_distance = result.get("size", [1920, 1080])[0] * 0.08
            if closest is not None and math.dist(closest["box"][:2], d["box"][:2]) <= max_distance:
                instance = closest["instanceId"]
            else:
                self.sequence += 1
                instance = f"visible:{self.sequence}"
            used.add(instance)
            face_up = d.get("faceUp") if isinstance(d.get("faceUp"), bool) else True if cid is not None else None
            entry = {"instanceId": instance, "cardId": cid, "name": d.get("name") if cid is not None else None,
                     "controller": controller, "owner": None, "zone": zone, "region": region,
                     "slot": d.get("slot"), "faceUp": face_up, "box": list(d["box"]),
                     "identity": "matched" if cid is not None else "unknown"}
            visible.append(entry)
            if shared:
                board["shared"].append(entry)
                if controller is None:
                    board["unassigned"].append(entry)
            elif controller is not None:
                board[controller][zone].append(entry)
        self.previous = copy.deepcopy(visible)
        return board


def unsupported_board(board):
    """The first FTK route has no opponent-interaction rules. Observing a card is not a negate detector."""
    if any(board["opponent"].values()) or any(c["controller"] == "opponent" for c in board["shared"]):
        return "对方公开区域出现卡片，超出当前无干扰 FTK 路线"
    if board["unassigned"]:
        return "共享额外怪兽区的控制方尚未确认"
    if board["shared"]:
        return "共享额外怪兽区存在首版路线未覆盖的卡片"
    if board["self"]["field"]:
        return "己方场地区存在首版路线未覆盖的卡片"
    return None

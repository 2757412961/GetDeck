import copy
import json
import math

from .config import ROOT
from .vision import normalize, overlap
from .board import PublicBoard, unsupported_board

IDS = {"sage": 15964, "utopia": 9575, "ray": 9914, "dragonar": 16471,
       "numeron": 12544, "manipulator": 11076, "rankup": 16473, "wok": 5978}
RANKS = {9575: 4, 9914: 4, 10977: 4, 16472: 4, 16471: 12, 12544: 1, 11076: 2}
ATKS = {9575: 2500, 9914: 2500, 10977: 2500, 16472: 2000, 16471: 3000, 12544: 0, 11076: 0}
EFFECT_SOURCE = {"search": ("utopia", "ascendedSearch"), "attach": ("rankup", "attachUtopiforce"),
                 "settleManipulator": ("rankup", "attachUtopiforce"), "burn": ("manipulator", "manipulatorBurn")}


class Tracker:
    def __init__(self, strict_start=True):
        self.strict_start = strict_start
        self.public_board = PublicBoard()
        deck = json.loads((ROOT / "strategy/decks/utopia-ftk.json").read_text(encoding="utf-8"))
        self.names = {c["konamiId"]: c["nameZh"] for c in deck["main"] + deck["extra"]}
        self.cards = []
        for section in ("main", "extra"):
            for entry in deck[section]:
                for index in range(entry["count"]):
                    cid = entry["konamiId"]
                    c = {"instanceId": f"{cid}:{index}", "cardId": cid, "owner": "self",
                         "zone": "deck" if section == "main" else "extra"}
                    if cid in RANKS:
                        c.update(rank=RANKS[cid], atk=ATKS[cid], materials=[])
                    elif cid in (6400, 9621, 9979, 15964, 16467, 21414, 21773):
                        c["level"] = 4
                    self.cards.append(c)
        self.positions = {}
        self.revision = 0
        self.pending = None
        self.normal_available = True
        self.last_event = None
        self.last_state = None
        self.inference_log = []

    def card(self, instance):
        return next(c for c in self.cards if c["instanceId"] == instance)

    def record_action(self, action, state, evidence=None):
        self.pending = {"action": copy.deepcopy(action), "before": copy.deepcopy(state), "evidence": evidence or {}}

    def observe(self, result):
        hud = result["hud"]
        public_field = self.public_board.observe(result)
        if hud.get("winner") and self.last_state is not None:
            self.revision += 1
            return {**copy.deepcopy(self.last_state), "revision": self.revision, "winner": hud["winner"], "legalActions": [], "publicField": public_field}, None
        if any(hud.get(k) is None for k in ("selfLp", "opponentLp", "turnNumber", "turnPlayer", "phase")):
            return None, "HUD 未完整识别：生命值、回合或阶段未知"
        if not self.strict_start:
            self.revision += 1
            self.last_state = {"revision": self.revision, "deckId": "utopia-ftk", **hud,
                               "stable": result["stable"], "promptPending": False, "interrupted": False,
                               "normalSummonAvailable": None, "cards": [], "publicField": public_field,
                               "legalActions": [], "responseWindow": False, "lastEvent": None}
            return self.last_state, None
        mapping, used = {}, set()
        for detection in result["cards"]:
            zone = {"hand": "hand", "selfMonster": "monster", "selfSpell": "spell"}.get(detection["region"])
            if not zone or not detection["cardId"]:
                continue
            options = [c for c in self.cards if c["cardId"] == detection["cardId"] and c["instanceId"] not in used]
            if not options:
                return None, "画面卡片数量超过固定卡表"
            # Preserve duplicate-copy identity using prior location; prefer visible copies over deck placeholders.
            def score(c):
                old = self.positions.get(c["instanceId"])
                distance = 0 if old is None else math.dist(old[:2], detection["box"][:2])
                return (c["zone"] != zone, old is None, distance)
            selected = min(options, key=score)
            instance = selected["instanceId"]
            mapping[instance] = {"zone": zone, "box": detection["box"]}
            used.add(instance)
        # Unknown cards in relevant areas cannot silently disappear from the game state.
        unknown = [d for d in result["cards"] if d["region"] in ("hand", "selfMonster") and d["cardId"] is None]
        if unknown:
            return None, f"己方有 {len(unknown)} 张卡片身份不确定"
        for instance, visible in mapping.items():
            c = self.card(instance)
            c["zone"] = visible["zone"]
            self.positions[instance] = visible["box"]
            if visible["zone"] == "monster":
                c.update(faceUp=True, negated=False)
        if self.pending:
            self._reconcile(result, mapping)
        elif self.last_state is None:
            # Only initialize on the complete empty-field starter, not in the middle of a duel.
            if hud["turnNumber"] != 1 or hud["turnPlayer"] != "self" or any(c["zone"] in ("monster", "spell") for c in self.cards):
                return None, "请从先攻、空场的主要阶段启动"
        if not self.pending and any(c["zone"] in ("hand", "monster") and c["instanceId"] not in mapping for c in self.cards):
            return None, "已跟踪的手牌或场上卡片未在当前画面确认"
        self.revision += 1
        state = {"revision": self.revision, "deckId": "utopia-ftk", **hud,
                 "stable": result["stable"], "promptPending": False,
                 "interrupted": unsupported_board(public_field) is not None,
                 "boardStopReason": unsupported_board(public_field), "publicField": public_field,
                 "normalSummonAvailable": self.normal_available, "cards": copy.deepcopy(self.cards),
                 "legalActions": [], "responseWindow": False, "lastEvent": self.last_event}
        self.last_state = state
        return state, None

    def _reconcile(self, result, visible):
        """Commit tracked hidden metadata only after visible outcome evidence, never on click alone."""
        pending = self.pending
        a, before, evidence = pending["action"], pending["before"], pending["evidence"]
        kind, source = a["kind"], a.get("cardInstanceId")
        def shown(instance, zone="monster"):
            return visible.get(instance, {}).get("zone") == zone
        def old(instance):
            return next(c for c in before["cards"] if c["instanceId"] == instance)
        ok = False
        if kind in ("specialSummon", "normalSummon"):
            ok = shown(source) and not any(d["region"] == "hand" and d["cardId"] == self.card(source)["cardId"] for d in result["cards"])
            if ok and kind == "normalSummon": self.normal_available = False
        elif kind == "xyzSummon":
            targets = a["materialInstanceIds"]
            ok = shown(source) and all(t not in visible for t in targets)
            if ok:
                inherited = [m for t in targets for m in old(t).get("materials", [])]
                self.card(source)["materials"] = targets + inherited
                for t in targets + inherited: self.card(t).update(zone="material", materials=[])
        elif kind == "activateSpell" and "summonInstanceId" in a:
            target, summon = a["targetInstanceId"], a["summonInstanceId"]
            ok = shown(summon) and target not in visible
            if ok:
                mats = [target] + old(target).get("materials", [])
                self.card(summon)["materials"] = mats
                for t in mats: self.card(t).update(zone="material", materials=[])
                self.card(source)["zone"] = "grave"
        elif kind == "activateEffect":
            effect = a["effect"]
            if effect == "ascendedSearch":
                ok = any(shown(c["instanceId"], "hand") for c in self.cards if c["cardId"] == a["searchCardId"])
            elif effect == "dragonarSummon":
                ok = shown(a["summonInstanceId"])
                if ok:
                    self.card(source)["materials"] = [m for m in old(source)["materials"] if m not in a["detachInstanceIds"]]
                    for t in a["detachInstanceIds"]: self.card(t).update(zone="grave", materials=[])
            elif effect == "attachUtopiforce":
                ok = evidence.get("materialVerified") == source
                if ok:
                    self.card(source)["zone"] = "material"
                    self.card(a["targetInstanceId"])["materials"] = [source]
            elif effect == "numeronBoost":
                # OCR must observe actual attack value, not an assumed 13000.
                atk = evidence.get("observedAtk")
                ok = shown(source) and atk is not None and atk > old(source)["atk"]
                if ok:
                    self.card(source).update(atk=atk, materials=[])
                    for t in a["detachInstanceIds"]: self.card(t)["zone"] = "grave"
            elif effect == "manipulatorBurn":
                ok = result["hud"]["opponentLp"] < before["opponentLp"]
        elif kind == "setSpell":
            box = evidence.get("setBox")
            ok = box is not None and any(d["region"] == "selfSpell" and overlap(d["box"], box) > 0.25 for d in result["cards"])
            if ok:
                self.card(source).update(zone="spell", faceUp=False, setTurn=before["turnNumber"])
                self.positions[source] = box
        elif kind == "endTurn":
            ok = result["hud"]["phase"] == "end" or result["hud"]["turnNumber"] == before["turnNumber"] + 1
        elif kind == "declineEffect":
            ok = evidence.get("declined") is True
        elif kind == "activateSpell" and "tributeInstanceId" in a:
            tribute = a["tributeInstanceId"]
            gain = result["hud"]["selfLp"] - before["selfLp"]
            ok = tribute not in visible and gain == old(tribute)["atk"] and evidence.get("resolvedAtChain1") is True
            if ok:
                self.card(tribute)["zone"] = self.card(source)["zone"] = "grave"
                self.last_event = {"type": "lpGain", "player": "self", "sourceInstanceId": source,
                                   "amount": gain, "chainLink": 1, "canTrigger": True}
        if ok:
            self.inference_log.append({"action": a["id"], "hiddenState": "materials and normal-summon usage inferred from confirmed route transition"})
            self.pending = None


def candidates(state, step, bindings=None):
    """Candidate semantic actions; executor must still verify actual UI availability before input."""
    b = bindings or {}
    cards = state["cards"]
    def find(cid, zone):
        return next((c["instanceId"] for c in cards if c["cardId"] == cid and c["zone"] == zone), None)
    if not b:
        for key, cid in IDS.items(): b[key] = find(cid, "hand" if key in ("sage", "wok") else "deck" if key == "rankup" else "extra")
        b["rankup"] = find(IDS["rankup"], "hand") or b["rankup"]
        b["normal"] = next((c["instanceId"] for c in cards if c["zone"] == "hand" and c.get("level") == 4 and c["instanceId"] != b["sage"]), None)
    if not all(b.get(key) for key in (*IDS, "normal")):
        return []
    def c(key): return next((c for c in cards if c["instanceId"] == b.get(key)), {})
    a = {"id": f"{state['revision']}:{step}"}
    if step in ("sage", "normal"):
        a.update(kind="specialSummon" if step == "sage" else "normalSummon", cardInstanceId=b[step])
    elif step in ("utopia", "ray"):
        a.update(kind="xyzSummon", cardInstanceId=b[step], materialInstanceIds=[b["sage"], b["normal"]] if step == "utopia" else [b["utopia"]])
    elif step == "rankup": a.update(kind="activateSpell", cardInstanceId=b["rankup"], targetInstanceId=b["ray"], summonInstanceId=b["dragonar"])
    elif step in ("numeron", "manipulator"):
        a.update(kind="activateEffect", cardInstanceId=b["dragonar"], effect="dragonarSummon", summonInstanceId=b[step], detachInstanceIds=c("dragonar").get("materials", [])[:2])
    elif step == "search":
        a.update(kind="declineEffect" if c("rankup").get("zone") == "hand" else "activateEffect", cardInstanceId=b["utopia"], effect="ascendedSearch", searchCardId=IDS["rankup"])
    elif step in ("attach", "settleManipulator"):
        a.update(kind="activateEffect" if step == "attach" else "declineEffect", cardInstanceId=b["rankup"], effect="attachUtopiforce", targetInstanceId=b["numeron"])
    elif step == "boost": a.update(kind="activateEffect", cardInstanceId=b["numeron"], effect="numeronBoost", detachInstanceIds=[b["rankup"]])
    elif step == "set": a.update(kind="setSpell", cardInstanceId=b["wok"])
    elif step == "end": a.update(kind="endTurn")
    elif step == "wok": a.update(kind="activateSpell", cardInstanceId=b["wok"], tributeInstanceId=b["numeron"], stat="atk")
    elif step == "burn": a.update(kind="activateEffect", cardInstanceId=b["manipulator"], effect="manipulatorBurn")
    else: return []
    return [a]

"""Rules and UI evidence for actions supported by the live Pilot adapter."""
import re

from .config import pixels
from .vision import normalize


EFFECT_PROMPTS = {
    "search": ("utopia", "ascendedSearch"),
    "attach": ("rankup", "attachUtopiforce"),
    "settleManipulator": ("rankup", "attachUtopiforce"),
    "manipulator": ("dragonar", "dragonarSummon"),
    "wok": ("wok", "wokActivate"),
    "burn": ("manipulator", "manipulatorBurn"),
}
ACTIVATION_PROMPT = re.compile(r"(?:是否(?:要)?|要|可以|请选择|請選擇)(?:连锁|連鎖)?(?:发动|發動)|(?:发动|發動).{0,30}(?:效果吗|效果嗎)")
SELECTION_PROMPT = re.compile(r"(?:请选择|請選擇|選択してください|^select(?:a|the|up|one))", re.I)
CHAIN_LABEL = re.compile(r"(?:chain|连锁|連鎖)\s*([1-9]\d*)", re.I)
PROMPT_ALIASES = {
    11076: ("编号43 魂魄傀儡鬼", "编号43 灵魂人偶", "No.43 魂魄傀儡鬼ソウル・マリオネッター"),
}
SELECTION_SUBJECTS = {
    "extra-deck": r"额外(?:卡组|牌组)|額外(?:卡組|牌組)|extradeck",
    "summon": r"(?:特殊|超量)召[唤喚]|specialsummon|xyzsummon",
    "material": r"素材|material",
    "target": r"对象|對象|作为目标|作為目標|target",
    "tribute": r"解放|祭品|tribute",
    "search": r"加入手[牌卡]|加到手[牌卡]|add.{0,25}hand",
    "placement": r"区域|區域|位置|zone|plac(?:e|ement)",
    "stat": r"攻击力|攻擊力|守备力|守備力|atk|def",
}


def unique_button(tokens, labels):
    allowed = {normalize(label) for label in labels}
    matches = [token for token in tokens if normalize(token["text"]) in allowed]
    return matches[0] if len(matches) == 1 else None


def in_dialog(tokens, profile, shape):
    left, top, right, bottom = pixels(profile["regions"]["dialog"], shape)
    return [t for t in tokens if left <= (t["box"][0] + t["box"][2]) / 2 <= right
            and top <= (t["box"][1] + t["box"][3]) / 2 <= bottom]


def effect_dialog(tokens, profile, shape, names):
    """Require an activation question naming the whole card inside the dialog."""
    dialog = in_dialog(tokens, profile, shape)
    yes = unique_button(dialog, profile["menu"]["yes"])
    no = unique_button(dialog, profile["menu"]["no"])
    if not yes or not no or not names:
        return None
    wanted = {normalize(name) for name in names if name}
    # OCR may split a question and card title across nearby lines above its buttons.
    buttons_top = min(yes["box"][1], no["box"][1])
    captions = [t for t in dialog if t["box"][3] <= buttons_top]
    for question in captions:
        caption = normalize(question["text"])
        if not ACTIVATION_PROMPT.search(caption):
            continue
        qx, qy, qr, qb = question["box"]
        max_gap = max(1, qb - qy) * 2
        prefix, _, suffix = re.split(r"(发动|發動)", caption, maxsplit=1)
        title = re.sub(r"(?:的)?(?:[①②③④]?(?:效果|卡片))?(?:吗|嗎)?$", "", suffix)
        if title in wanted or prefix in wanted:
            return {"yes": yes, "no": no}
        if title:
            continue
        for candidate in captions:
            x, y, right, bottom = candidate["box"]
            if (normalize(candidate["text"]) in wanted
                    and max(x, qx) <= min(right, qr) + max_gap
                    and max(y, qy) <= min(bottom, qb) + max_gap):
                return {"yes": yes, "no": no}
    return None


def prompt_names(card_id, names):
    return (names.get(card_id), *PROMPT_ALIASES.get(card_id, ()))


def selection_visible(tokens, profile, shape, purpose):
    lines = [normalize(t["text"]) for t in in_dialog(tokens, profile, shape)]
    subject = SELECTION_SUBJECTS[purpose]
    return any(re.search(subject, line, re.I)
               and (purpose == "extra-deck" or re.search(r"选择|選擇|选取|選択|select|choose", line, re.I))
               for line in lines)


def check(status, reason):
    return {"status": status, "reason": reason}


def observe_window(state, tokens, profile, shape, names, bindings):
    """Describe visible UI evidence without inferring priority from phase or generic buttons."""
    if state.get("chainPending") is not False or any(CHAIN_LABEL.search(t["text"]) for t in tokens):
        return {"kind": "chain-or-unknown"}
    dialog = in_dialog(tokens, profile, shape)
    text = {normalize(t["text"]) for t in tokens}
    if bindings:
        sources = {c["instanceId"]: c for c in state["cards"]}
        candidates = []
        for key, effect in set(EFFECT_PROMPTS.values()):
            instance = bindings.get(key)
            source = sources.get(instance)
            if source and effect_dialog(tokens, profile, shape, prompt_names(source["cardId"], names)):
                candidates.append({"kind": "named-effect", "sourceInstanceId": instance, "effect": effect})
        if len(candidates) == 1:
            return candidates[0]
    labels = profile["menu"]
    yes = {normalize(label) for label in labels["yes"]}
    no = {normalize(label) for label in labels["no"]}
    if ((yes.intersection(text) and no.intersection(text)) or {"是", "yes"}.intersection(text)
            or any(ACTIVATION_PROMPT.search(line) for line in text)
            or any(SELECTION_PROMPT.search(normalize(t["text"])) for t in dialog)):
        return {"kind": "unknown-prompt"}
    return {"kind": "no-visible-prompt"}


def check_action(state, action):
    """Return probe eligibility. Only a later menu check can authorize the action click."""
    window = state["duelWindow"]
    kind, phase = action["kind"], state["phase"]
    own_turn = state["turnPlayer"] == "self"
    if state["interrupted"] or state.get("winner"):
        return check("rejected", "当前场面不允许继续路线")
    if not state["stable"] or window["kind"] == "chain-or-unknown":
        return check("wait", "等待清晰画面与连锁结束")
    if window["kind"] == "unknown-prompt":
        return check("unsupported", "当前提示用途或来源未确认")

    source_id = action.get("cardInstanceId")
    cards = {card["instanceId"]: card for card in state["cards"]}
    source = cards.get(source_id)
    if kind != "endTurn" and (not source or source.get("owner") != "self"):
        return check("rejected", "来源卡片实例或控制方不匹配")
    if window["kind"] == "named-effect":
        effect = "wokActivate" if kind == "activateSpell" and "tributeInstanceId" in action else action.get("effect")
        if (kind not in ("activateEffect", "declineEffect", "activateSpell")
                or source_id != window["sourceInstanceId"] or effect != window["effect"]):
            return check("wait", "先处理当前具名效果提示")
    elif not own_turn:
        return check("wait", "等待带来源卡片的对手回合响应提示")

    if kind in ("normalSummon", "specialSummon", "xyzSummon", "setSpell", "endTurn"):
        if not own_turn or phase not in ("main1", "main2"):
            return check("rejected", "该动作需要己方主要阶段")
        if kind == "normalSummon" and state.get("normalSummonAvailable") is not True:
            return check("rejected", "本回合通常召唤额度不可用")
        if kind in ("normalSummon", "specialSummon", "setSpell") and source["zone"] != "hand":
            return check("rejected", "当前路线需要从手牌执行此动作")
        if kind == "xyzSummon" and source["zone"] != "extra":
            return check("rejected", "超量召唤来源不在额外牌组")
    elif kind == "activateSpell":
        if "tributeInstanceId" in action:
            set_turn = source.get("setTurn")
            if (source["zone"] != "spell" or source.get("faceUp") is not False
                    or type(set_turn) is not int or set_turn >= state["turnNumber"]):
                return check("rejected", "中华锅须在较早回合盖放并确认位置")
        elif not own_turn or phase not in ("main1", "main2") or source["zone"] != "hand":
            return check("rejected", "当前升阶魔法路线需要在己方主要阶段从手牌发动")
    elif kind == "activateEffect":
        effect = action.get("effect")
        effect_sources = {"ascendedSearch": (9575, "monster"), "attachUtopiforce": (16473, "grave"),
                          "manipulatorBurn": (11076, "monster"), "dragonarSummon": (16471, "monster"),
                          "numeronBoost": (12544, "monster")}
        if effect not in effect_sources:
            return check("unsupported", "该效果尚未接入规则检查")
        if (source["cardId"], source["zone"]) != effect_sources[effect]:
            return check("rejected", "效果来源卡片或区域不匹配")
        if source.get("negated") is True:
            return check("rejected", "来源效果已被无效，当前路线停止")
        if effect in ("ascendedSearch", "attachUtopiforce", "manipulatorBurn") and window["kind"] != "named-effect":
            return check("wait", "等待该诱发效果的具名提示")
        if effect == "numeronBoost" and (not own_turn or phase not in ("main1", "main2")):
            return check("rejected", "源数龙起动效果需要己方主要阶段")
    elif kind != "declineEffect" or window["kind"] != "named-effect":
        return check("unsupported", "当前动作不在规则检查范围内")

    return check("probe", "可核验当前操作菜单")

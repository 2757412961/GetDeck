from .routes import DEFAULT_ROUTE

"""User-facing labels shared by the native desktop widgets."""
REGIONS = {
    "hand": "我方手牌", "selfMonster": "我方怪兽区", "selfSpell": "我方魔陷区", "selfField": "我方场地区",
    "selfGrave": "我方墓地", "selfBanished": "我方除外区", "opponentMonster": "对方怪兽区", "opponentSpell": "对方魔陷区",
    "opponentField": "对方场地区", "opponentGrave": "对方墓地", "opponentBanished": "对方除外区",
    "extraMonsterLeft": "共享额外区 · 左", "extraMonsterRight": "共享额外区 · 右",
    "phase": "回合 / 阶段", "selfLp": "我方 LP", "opponentLp": "对方 LP", "detail": "卡片详情面板", "dialog": "选择弹窗",
    "activationCard": "发动提示卡图",
    "extraDeck": "额外牌组点击点", "phaseButton": "阶段按钮点击点", "unknown": "区域未知",
}
STEPS = DEFAULT_ROUTE["steps"]
PHASES = {"main1": "主要阶段 1", "main2": "主要阶段 2", "draw": "抽卡阶段", "standby": "准备阶段", "battle": "战斗阶段", "end": "结束阶段"}


def label_step(key):
    return dict(STEPS).get(key, "等待胜利确认" if key == "victory" else "等待局面")


def event_text(event):
    if "decision" in event:
        d = event["decision"]
        status = {"action": "下一步", "confirmed": "已确认", "wait": "等待", "complete": "对局完成", "paused": "已停止", "unsupported": "需人工处理"}.get(d["status"], d["status"])
        rule = d.get("ruleId", "").split(":")[-1]
        return f"{status}：{d.get('reason') or label_step(rule or event.get('step'))}"
    key = event.get("event")
    if key == "countdown": return f"{event['seconds']} 秒后开始，请切回模拟器窗口"
    if key == "ready": return "识别引擎就绪；当前为" + ("自动执行" if event["mode"] == "execute" else "仅观察")
    if key == "executed": return "已完成鼠标步骤，正在等待游戏结果确认"
    if key == "focused": return "模拟器已回到前台，重新读取画面"
    if key in ("stopped", "paused", "resumed", "waiting-focus"): return event.get("reason", key)
    if event.get("status") == "observed": return "已更新双方公开局面"
    return event.get("reason", "已更新运行状态")

import json
import time
from contextlib import ExitStack
from pathlib import Path

from .bridge import NodeBridge
from .card_knowledge import CardKnowledge
from .duel_rules import EFFECT_PROMPTS, check, check_action, observe_window
from .executor import Executor
from .tracker import Tracker
from .vision import Vision, write_report
from .window import GameWindow
from .wgc import WgcFrameTimeout
from .session import calibration_issue
from .control import SessionCancelled


def run(profile, title, output, execute=False, max_frames=0, *, control=None, on_frame=None, on_event=None,
        target_hwnd=None, startup_delay=5, capture_backend="mss"):
    from .session import RunReport
    if execute and capture_backend == "wgc":
        raise ValueError("自动打牌需使用前台兼容（mss）")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with RunReport(output, title, execute) as report, ExitStack() as resources:
        def publish(event):
            report.record(event)
            if on_event:
                on_event(event)
        return _run(profile, title, output, execute, max_frames, control, on_frame,
                    publish, target_hwnd, startup_delay, capture_backend, resources)


def _run(profile, title, output, execute, max_frames, control, on_frame, on_event,
         target_hwnd, startup_delay, capture_backend, resources):
    window = GameWindow(title, profile, hwnd=target_hwnd) if target_hwnd is not None else GameWindow(title, profile)
    if control:
        window.check_cancel = control.check
        control.check()
    if execute:
        issue = calibration_issue(profile)
        if issue:
            raise RuntimeError(f"{issue}（calibrate）")
    if execute and list(window.geometry()[2:]) != profile["referenceSize"]:
        raise RuntimeError("游戏区域尺寸与校准配置不一致；请恢复尺寸或重新校准")
    tracker = Tracker(strict_start=execute)
    vision = Vision(profile)
    executor = Executor(window, vision, tracker, profile) if execute else None
    knowledge = CardKnowledge(enabled=profile.get("cardKnowledge", {}).get("enabled", True))
    try:
        worker = NodeBridge("strategy/service.mjs") if execute else None
        if control:
            vision.recognizer.bridge.check_cancel = control.check
            if worker:
                worker.check_cancel = control.check
    except BaseException:
        knowledge.close()
        vision.close()
        raise
    step, bindings, awaiting = None, None, False
    count, unreadable_since, rule_wait_since = 0, None, None
    published_knowledge = {}
    try:
        with (output / "events.jsonl").open("a", encoding="utf-8") as log:
            def emit(event):
                line = json.dumps(event, ensure_ascii=False)
                print(line, flush=True); log.write(line + "\n"); log.flush()
                if on_event:
                    on_event(event)
            grab_window = resources.enter_context(window.wgc()) if capture_backend == "wgc" else None
            emit({"event": "ready", "mode": "execute" if execute else "observe-only", "window": window.title,
                  "captureBackend": capture_backend})
            if not grab_window:
                emit({"event": "countdown", "seconds": startup_delay, "reason": "请将模拟器切到前台；F8 可停止"})
                (control.sleep if control else time.sleep)(startup_delay)
            waiting_focus, waiting_frame = False, False
            while not max_frames or count < max_frames:
                if control:
                    control.check()
                    if control.wait_if_paused(emit):
                        unreadable_since = rule_wait_since = None
                        continue
                    if window.stop_requested():
                        control.stop("F8 停止")
                        control.check()
                    if not grab_window and not window.is_foreground():
                        unreadable_since = rule_wait_since = None
                        if execute and awaiting:
                            raise InterruptedError("等待动作确认时窗口失焦，已停止执行")
                        if not waiting_focus:
                            emit({"event": "waiting-focus", "reason": "等待模拟器回到前台，期间不截图、不点击"})
                            waiting_focus = True
                        control.sleep(0.15)
                        continue
                    if waiting_focus:
                        emit({"event": "focused", "mode": "execute" if execute else "observe-only"})
                        waiting_focus = False
                if grab_window:
                    try:
                        image = grab_window()
                    except WgcFrameTimeout as error:
                        if not count:
                            raise
                        if not waiting_frame:
                            emit({"event": "waiting-frame", "reason": str(error)})
                            waiting_frame = True
                        continue
                    if waiting_frame:
                        emit({"event": "frame-received", "reason": "WGC 已恢复取帧"})
                        waiting_frame = False
                else:
                    window.guard()
                    image = window.capture()
                result = vision.analyze(image)
                knowledge.update(result)
                result["cardKnowledge"] = knowledge.snapshot()
                for event in knowledge.drain_events():
                    emit(event)
                if result["cardKnowledge"] != published_knowledge:
                    published_knowledge = result["cardKnowledge"]
                    emit({"event": "card-knowledge", "status": "snapshot", "cards": published_knowledge})
                analyzed_image = image
                if on_frame:
                    on_frame(image.copy(), result)
                if control:
                    control.check()
                    if control.paused.is_set():
                        continue
                count += 1
                state, error = tracker.observe(result)
                if state is not None:
                    state["cardKnowledge"] = result["cardKnowledge"]
                if error:
                    emit({"frame": count, "status": "wait", "reason": error})
                    if execute:
                        if unreadable_since is None: unreadable_since = time.monotonic()
                        if time.monotonic() - unreadable_since > 20:
                            raise RuntimeError("连续 20 秒无法获得完整可靠局面，停止")
                else:
                    unreadable_since = None
                    if not execute:
                        emit({"frame": count, "status": "observed", "state": state})
                    else:
                        evidence_window = observe_window(state, result.get("texts", []), profile, image.shape,
                                                         bindings, result.get("promptCards", ()))
                        state["duelWindow"] = evidence_window
                        window_kind = evidence_window["kind"]
                        card_effect = window_kind == "card-effect"
                        state["promptPending"] = window_kind in ("unknown-prompt", "card-effect")
                        state["responseWindow"] = card_effect
                        if card_effect:
                            state["prompt"] = {"sourceInstanceId": evidence_window["sourceInstanceId"],
                                               "effect": evidence_window["effect"]}
                        if window_kind == "chain-or-unknown" and state.get("chainPending") is False:
                            state["chainPending"] = True

                        rule_check, verified = None, None
                        running = not state.get("interrupted") and not state.get("winner")
                        if running and window_kind == "unknown-prompt":
                            rule_check = check("unsupported", "当前提示用途或来源未确认，等待人工处理")
                        elif running and awaiting and tracker.pending is not None:
                            rule_check = check("wait", "等待当前动作的可见结果")
                        elif running and not awaiting and state["stable"] and state.get("chainPending") is False:
                            plan = worker.request({"command": "prepare", "state": state})
                            proposal = plan["decision"]
                            if proposal["status"] == "probe":
                                offer = proposal["action"]
                                rule_check = check_action(state, offer)
                                if rule_check["status"] == "probe":
                                    if control and not control.begin_action():
                                        continue
                                    if executor.probe(offer, state) is not True:
                                        raise RuntimeError("菜单探测未确认当前动作")
                                    verified = offer
                                    state["legalActions"] = [offer]
                                    rule_check = None
                            elif proposal["status"] == "wait" and (card_effect or plan["step"] in EFFECT_PROMPTS
                                                                   or state["turnPlayer"] == "opponent"):
                                rule_check = check("wait", "等待当前路线允许的阶段或可核对来源卡图的效果提示")
                        if rule_check:
                            emit({"frame": count, "ruleCheck": rule_check})
                            if rule_check["status"] == "rejected":
                                raise RuntimeError(rule_check["reason"])
                            decision = {"status": "wait", "reason": rule_check["reason"]}
                        else:
                            response = worker.request({"state": state})
                            decision, step, bindings = response["decision"], response["step"], response["bindings"]
                        emit({"frame": count, "decision": decision, "step": step})
                        if decision["status"] == "wait":
                            if rule_wait_since is None:
                                rule_wait_since = time.monotonic()
                            if time.monotonic() - rule_wait_since >= profile["maxActionSeconds"]:
                                raise RuntimeError(f"等待规则证据或动作结果超时：{decision.get('reason', '')}")
                        else:
                            rule_wait_since = None
                        if decision["status"] == "action":
                            if verified is None or decision["action"] != verified:
                                raise RuntimeError("策略动作与本轮菜单核验不一致")
                            evidence = executor.execute(decision["action"])
                            tracker.record_action(decision["action"], state, evidence)
                            awaiting = True
                            emit({"event": "executed", "action": decision["action"], "evidence": evidence, "inputs": executor.trace})
                            executor.trace = []
                        elif decision["status"] == "confirmed":
                            awaiting = False
                            if control:
                                control.end_action()
                        elif decision["status"] == "complete":
                            write_report(image, result, output / "complete")
                            return
                        elif decision["status"] in ("paused", "unsupported"):
                            raise RuntimeError(decision["reason"])
                        elif control and not awaiting:
                            control.end_action()
                write_report(image, result, output / "latest")
                (control.sleep if control else time.sleep)(profile["frameInterval"])
    except BaseException as error:
        with (output / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"event": "stopped", "reason": str(error), "inputs": executor.trace if executor else []}, ensure_ascii=False) + "\n")
        if on_event:
            on_event({"event": "stopped", "reason": str(error)})
        try:
            if 'result' in locals():
                write_report(analyzed_image, result, output / "stopped")
        except Exception:
            pass
        if not isinstance(error, SessionCancelled):
            raise
    finally:
        if control:
            control.end_action()
        try:
            if worker is not None:
                worker.close()
        finally:
            try:
                knowledge.close()
                for event in knowledge.drain_events():
                    if on_event:
                        on_event(event)
                    with (output / "events.jsonl").open("a", encoding="utf-8") as log:
                        log.write(json.dumps(event, ensure_ascii=False) + "\n")
            finally:
                vision.close()

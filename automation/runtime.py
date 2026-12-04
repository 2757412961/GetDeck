import json
import time
from pathlib import Path

from .bridge import NodeBridge
from .card_knowledge import CardKnowledge
from .executor import Executor
from .tracker import Tracker
from .vision import Vision, write_report
from .window import GameWindow
from .session import calibration_issue
from .control import SessionCancelled


def run(profile, title, output, execute=False, max_frames=0, *, control=None, on_frame=None, on_event=None, target_hwnd=None, startup_delay=5):
    from .session import RunReport
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with RunReport(output, title, execute) as report:
        def publish(event):
            report.record(event)
            if on_event:
                on_event(event)
        return _run(profile, title, output, execute, max_frames, control, on_frame,
                    publish, target_hwnd, startup_delay)


def _run(profile, title, output, execute, max_frames, control, on_frame, on_event,
         target_hwnd, startup_delay):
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
    count, unreadable_since = 0, None
    published_knowledge = {}
    try:
        with (output / "events.jsonl").open("a", encoding="utf-8") as log:
            def emit(event):
                line = json.dumps(event, ensure_ascii=False)
                print(line, flush=True); log.write(line + "\n"); log.flush()
                if on_event:
                    on_event(event)
            emit({"event": "ready", "mode": "execute" if execute else "observe-only", "window": window.title})
            emit({"event": "countdown", "seconds": startup_delay, "reason": "请将模拟器切到前台；F8 可停止"})
            (control.sleep if control else time.sleep)(startup_delay)
            waiting_focus = False
            while not max_frames or count < max_frames:
                if control:
                    control.check()
                    if control.wait_if_paused(emit):
                        unreadable_since = None
                        continue
                    if window.stop_requested():
                        control.stop("F8 停止")
                        control.check()
                    if not window.is_foreground():
                        unreadable_since = None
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
                        executor.geometry = window.guard()
                        executor.deadline = time.monotonic() + profile["maxActionSeconds"]
                        executor.optional_prompt(state, step, bindings)
                        # A generic yes/no popup is not sufficient to identify the source effect.
                        if not awaiting and state["stable"] and not state["chainPending"] and not state["interrupted"] and not state.get("winner"):
                            from .vision import find_text
                            if not state["promptPending"]:
                                state["responseWindow"] = find_text(result.get("texts", []), profile["menu"]["yes"]) is not None
                            plan = worker.request({"command": "prepare", "state": state})
                            if plan["decision"]["status"] == "probe":
                                offer = plan["decision"]["action"]
                                if control and not control.begin_action():
                                    continue
                                executor.probe(offer, state)
                                state["legalActions"] = [offer]
                        response = worker.request({"state": state})
                        decision, step, bindings = response["decision"], response["step"], response["bindings"]
                        emit({"frame": count, "decision": decision, "step": step})
                        if decision["status"] == "action":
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

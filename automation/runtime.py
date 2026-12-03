import json
import time
from pathlib import Path

from .bridge import NodeBridge
from .executor import Executor
from .tracker import Tracker, candidates
from .vision import Vision, write_report
from .window import GameWindow
from .layout import unverified_targets
from .control import SessionCancelled


def run(profile, title, output, execute=False, max_frames=0, *, control=None, on_frame=None, on_event=None, target_hwnd=None, startup_delay=5):
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    window = GameWindow(title, profile, hwnd=target_hwnd) if target_hwnd is not None else GameWindow(title, profile)
    if control:
        window.check_cancel = control.check
        control.check()
    if execute and profile["calibrated"] is not True:
        raise RuntimeError("先运行 calibrate 并保存校准配置，再启用 --execute")
    if execute and unverified_targets(profile):
        raise RuntimeError("点击目标尚未获得定位证据，请重新校准：" + ", ".join(unverified_targets(profile)))
    if execute and list(window.geometry()[2:]) != profile["referenceSize"]:
        raise RuntimeError("游戏区域尺寸与校准配置不一致；请恢复尺寸或重新校准")
    tracker = Tracker(strict_start=execute)
    vision = Vision(profile)
    executor = Executor(window, vision, tracker, profile)
    try:
        worker = NodeBridge("strategy/service.mjs")
    except BaseException:
        vision.close()
        raise
    step, bindings, awaiting = "sage", None, False
    count, unreadable_since = 0, None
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
                if on_frame:
                    on_frame(image.copy(), result)
                if control:
                    control.check()
                    if control.paused.is_set():
                        continue
                count += 1
                state, error = tracker.observe(result)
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
                            proposed_step = step
                            if step == "search" and not state["promptPending"] and bindings and tracker.card(bindings["rankup"])["zone"] == "hand": proposed_step = "ray"
                            if step == "settleManipulator" and not state["promptPending"]: proposed_step = "wok"
                            if proposed_step in ("manipulator", "wok"):
                                from .vision import find_text
                                state["responseWindow"] = find_text(result["texts"], profile["menu"]["yes"]) is not None
                            offers = candidates(state, proposed_step, dict(bindings) if bindings else None)
                            # Verify source menu and current UI before presenting an action as legal.
                            right_window = state["turnPlayer"] == "self" if proposed_step not in ("manipulator", "wok", "burn") else state["responseWindow"] or state["promptPending"]
                            if offers and right_window:
                                if control and not control.begin_action():
                                    continue
                                executor.probe(offers[0], state)
                                state["legalActions"] = offers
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
            log.write(json.dumps({"event": "stopped", "reason": str(error), "inputs": executor.trace}, ensure_ascii=False) + "\n")
        if on_event:
            on_event({"event": "stopped", "reason": str(error)})
        try:
            worker.request({"command": "fail", "reason": str(error)})
            write_report(window.capture(), result if 'result' in locals() else {"cards": []}, output / "stopped")
        except Exception:
            pass
        if not isinstance(error, SessionCancelled):
            raise
    finally:
        if control:
            control.end_action()
        worker.close(); vision.close()

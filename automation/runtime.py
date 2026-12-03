import json
import time
from pathlib import Path

from .bridge import NodeBridge
from .executor import Executor
from .tracker import Tracker, candidates
from .vision import Vision, write_report
from .window import GameWindow
from .layout import unverified_targets


def run(profile, title, output, execute=False, max_frames=0):
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    window = GameWindow(title, profile)
    if execute and profile["calibrated"] is not True:
        raise RuntimeError("先运行 calibrate 并保存校准配置，再启用 --execute")
    if execute and unverified_targets(profile):
        raise RuntimeError("点击目标尚未获得定位证据，请重新校准：" + ", ".join(unverified_targets(profile)))
    if execute and list(window.geometry()[2:]) != profile["referenceSize"]:
        raise RuntimeError("游戏区域尺寸与校准配置不一致；请恢复尺寸或重新校准")
    tracker = Tracker(strict_start=execute)
    vision = Vision(profile)
    executor = Executor(window, vision, tracker, profile)
    worker = NodeBridge("strategy/service.mjs")
    step, bindings, awaiting = "sage", None, False
    count, unreadable_since = 0, None
    print(json.dumps({"event": "ready", "mode": "execute" if execute else "observe-only", "window": window.title}, ensure_ascii=False), flush=True)
    try:
        print("5 秒后开始，请将目标模拟器切到前台；F8 可随时停止。", flush=True)
        time.sleep(5)
        with (output / "events.jsonl").open("a", encoding="utf-8") as log:
            def emit(event):
                line = json.dumps(event, ensure_ascii=False)
                print(line, flush=True); log.write(line + "\n"); log.flush()
            while not max_frames or count < max_frames:
                window.guard()
                image = window.capture()
                result = vision.analyze(image)
                count += 1
                state, error = tracker.observe(result)
                if error:
                    emit({"frame": count, "status": "wait", "reason": error})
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
                        elif decision["status"] == "confirmed": awaiting = False
                        elif decision["status"] == "complete":
                            write_report(image, result, output / "complete")
                            return
                        elif decision["status"] in ("paused", "unsupported"):
                            raise RuntimeError(decision["reason"])
                write_report(image, result, output / "latest")
                time.sleep(profile["frameInterval"])
    except BaseException as error:
        with (output / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"event": "stopped", "reason": str(error), "inputs": executor.trace}, ensure_ascii=False) + "\n")
        try:
            worker.request({"command": "fail", "reason": str(error)})
            write_report(window.capture(), result if 'result' in locals() else {"cards": []}, output / "stopped")
        except Exception:
            pass
        raise
    finally:
        worker.close(); vision.close()

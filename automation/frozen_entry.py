"""Windowed EXE entry point; source CLI remains available via python -m automation."""
import argparse
import json
import os
import sys
import traceback
from pathlib import Path


def self_test(output, image=None):
    """Exercise shipped resources and MCP handshake without network or input control."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import cv2
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from automation.bridge import NodeBridge, node_executable
    from automation.card_knowledge import McpBridge
    from automation.config import ROOT, load_profile
    from automation.desktop import ConsoleWindow, configure_application
    from automation.vision import Vision

    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    app = QApplication([]); configure_application(app)
    window = ConsoleWindow(); window.show(); app.processEvents()
    frame = (cv2.imdecode(np.fromfile(image, dtype=np.uint8), cv2.IMREAD_COLOR) if image
             else np.zeros((360, 640, 3), dtype=np.uint8))
    if frame is None: raise ValueError("无法读取测试截图")
    vision = Vision(load_profile())
    try:
        result = vision.analyze(frame)
        # Explicitly exercise WASM/database IPC even if YOLO finds no cards.
        matches = vision.recognizer.bridge.request({"crops": []})
    finally:
        vision.close()
    with NodeBridge("strategy/service.mjs") as worker:
        strategy = worker.request({"command": "fail", "reason": "packaging self-test"})
    with McpBridge() as worker:
        mcp = worker.request({"command": "status"})
    window.model.set_source(frame)
    window.on_frame(frame, result); app.processEvents()
    window.grab().save(str(output / "window.png")); window.close()
    report = {"ok": True, "frozen": bool(getattr(sys, "frozen", False)),
              "resourceRoot": str(ROOT), "node": node_executable(),
              "cards": len(result.get("cards", [])), "wasm": matches, "strategy": strategy, "mcp": mcp}
    (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def main():
    from automation.config import DATA_DIR
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # A --windowed executable has no stdout/stderr; retain diagnostics on disk.
    stream = (DATA_DIR / "application.log").open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None: sys.stdout = stream
    if sys.stderr is None: sys.stderr = stream
    parser = argparse.ArgumentParser(description="GetDeck 本地对局工作台")
    parser.add_argument("--image"); parser.add_argument("--profile")
    parser.add_argument("--self-test", metavar="OUTPUT", help="离线检查打包资源，不操作游戏")
    args = parser.parse_args()
    try:
        if args.self_test: return self_test(args.self_test, args.image)
        from automation.desktop import launch
        return launch(args.image, args.profile)
    except Exception:
        traceback.print_exc(file=stream); stream.flush()
        if args.self_test:
            output = Path(args.self_test); output.mkdir(parents=True, exist_ok=True)
            (output / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        else:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"启动失败，详情见：\n{DATA_DIR / 'application.log'}", "GetDeck", 0x10)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

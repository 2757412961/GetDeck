import argparse
import json
import sys
from pathlib import Path

from .config import load_profile


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="GetDeck 本地模拟器识别与霍普 FTK 自动化")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("windows", help="列出可选择的窗口（支持任意模拟器）")
    gui = commands.add_parser("gui", help="打开 PySide6 本地桌面控制台")
    gui.add_argument("--image", help="打开本地截图进行离线校准")
    gui.add_argument("--profile", help="载入已保存的校准配置")
    inspect = commands.add_parser("inspect", help="离线识别截图，输出标注图和 JSON")
    inspect.add_argument("--image", required=True); inspect.add_argument("--output", default="automation/local/inspect")
    inspect.add_argument("--profile"); inspect.add_argument("--no-ocr", action="store_true")
    capture = commands.add_parser("capture", help="保存指定窗口的客户区截图")
    capture.add_argument("--window", required=True); capture.add_argument("--output", default="automation/local/window.png")
    calibrate = commands.add_parser("calibrate", help="校准模拟器游戏区域、HUD 和控制点")
    calibrate.add_argument("--image", required=True); calibrate.add_argument("--profile", default="automation/local/profile.json")
    layout = commands.add_parser("layout", help="从已裁好的游戏画面自动生成布局草稿和预览")
    layout.add_argument("--image", required=True); layout.add_argument("--output", default="automation/local/auto-layout.json")
    run = commands.add_parser("run", help="运行观察闭环；--execute 启用鼠标输入")
    run.add_argument("--window", required=True); run.add_argument("--profile", required=True)
    run.add_argument("--output", default="automation/local/run"); run.add_argument("--execute", action="store_true")
    run.add_argument("--max-frames", type=int, default=0)
    for command in (capture, run):
        command.add_argument("--backend", choices=("mss", "wgc"), default="mss", help="截图后端，WGC 用于获取画面或观察")
    args = parser.parse_args()
    if args.command == "gui":
        from .desktop import launch
        raise SystemExit(launch(args.image, args.profile))
    if args.command == "windows":
        from .window import list_windows
        print(json.dumps(list_windows(), ensure_ascii=False, indent=2)); return
    if args.command == "run":
        from .runtime import run
        if args.execute and args.backend == "wgc":
            parser.error("--execute 仅支持 --backend mss")
        run(load_profile(args.profile), args.window, args.output, args.execute, args.max_frames,
            capture_backend=args.backend); return
    if args.command == "capture":
        from .window import GameWindow
        import cv2
        window = GameWindow(args.window, load_profile())
        if args.backend == "mss":
            print("5 秒后截图，请将目标模拟器切到前台。", flush=True)
        frame = window.snapshot(args.backend)
        target = Path(args.output); target.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png", frame)[1].tofile(str(target)); return
    import cv2
    import numpy as np
    frame = cv2.imdecode(np.fromfile(args.image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None: raise ValueError("无法读取输入图片")
    if args.command == "layout":
        from .layout import detect_layout, render_layout
        profile = detect_layout(frame, load_profile())
        target = Path(args.output); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        cv2.imencode(".png", render_layout(frame, profile))[1].tofile(str(target.with_suffix(".png")))
        print(json.dumps(profile["layout"], ensure_ascii=False, indent=2)); return
    if args.command == "calibrate":
        from .calibrate import calibrate
        existing = load_profile(args.profile) if Path(args.profile).exists() else load_profile()
        calibrate(frame, existing, args.profile); return
    from .vision import Vision, write_report
    vision = Vision(load_profile(args.profile), use_ocr=not args.no_ocr)
    try:
        result = vision.analyze(frame)
        write_report(frame, result, args.output)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        vision.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("用户停止")

import json
from pathlib import Path


def calibrate(image, profile, destination):
    """One-time emulator layout editor. Coordinates are viewport-relative, never global pixels."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    from PIL import Image, ImageTk
    import cv2

    original = image
    viewport_image = image
    root = tk.Tk(); root.title("GetDeck 模拟器区域校准")
    scale = min(1200 / image.shape[1], 740 / image.shape[0], 1)
    selected = tk.StringVar(value="viewport")
    keys = ["viewport"] + list(profile["regions"]) + list(profile["points"])
    ttk.Label(root, text="先框选游戏画面并点“使用游戏区域”；再逐项框选区域/单击控制点。F8 为运行时停止键。").pack()
    ttk.Combobox(root, values=keys, textvariable=selected, state="readonly").pack(fill="x")
    canvas = tk.Canvas(root); canvas.pack()
    photo, start, last, drawn = None, None, None, None
    touched = set()
    viewport_applied = False

    def render():
        nonlocal photo, scale
        scale = min(1200 / viewport_image.shape[1], 740 / viewport_image.shape[0], 1)
        im = Image.fromarray(cv2.cvtColor(viewport_image, cv2.COLOR_BGR2RGB))
        photo = ImageTk.PhotoImage(im.resize((round(im.width * scale), round(im.height * scale))))
        canvas.config(width=photo.width(), height=photo.height()); canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=photo)

    def press(e):
        nonlocal start
        start = (e.x, e.y)

    def release(e):
        nonlocal last, drawn
        if start is None: return
        w, h = viewport_image.shape[1] * scale, viewport_image.shape[0] * scale
        x1, x2 = sorted([max(0, min(w, start[0])), max(0, min(w, e.x))])
        y1, y2 = sorted([max(0, min(h, start[1])), max(0, min(h, e.y))])
        key = selected.get()
        if drawn: canvas.delete(drawn)
        if key in profile["points"]:
            profile["points"][key] = [e.x / w, e.y / h]
            drawn = canvas.create_oval(e.x - 5, e.y - 5, e.x + 5, e.y + 5, outline="red", width=3)
        else:
            if x2 - x1 < 5 or y2 - y1 < 5: return
            last = [x1 / w, y1 / h, x2 / w, y2 / h]
            if key != "viewport": profile["regions"][key] = last
            drawn = canvas.create_rectangle(x1, y1, x2, y2, outline="red", width=3)
        touched.add(key)

    def use_viewport():
        nonlocal viewport_image, viewport_applied
        if selected.get() != "viewport" or last is None: return
        l, t, r, b = last
        profile["viewport"] = last
        viewport_image = original[round(t * original.shape[0]):round(b * original.shape[0]), round(l * original.shape[1]):round(r * original.shape[1])]
        profile["referenceSize"] = [viewport_image.shape[1], viewport_image.shape[0]]
        touched.clear(); touched.add("viewport")
        viewport_applied = True
        selected.set("hand"); render()

    def save():
        if not viewport_applied:
            messagebox.showerror("尚未完成", "请先框选并使用游戏区域"); return
        required = set(keys) - {"detail"}
        if not required.issubset(touched):
            messagebox.showerror("尚未完成", "还需校准：" + ", ".join(sorted(required - touched))); return
        profile["calibrated"] = True
        target = Path(destination); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        root.destroy()

    color = tk.StringVar(value=profile["selfPhaseColor"])
    ttk.Label(root, text="己方回合阶段按钮颜色（需要对照实际画面）").pack()
    ttk.Combobox(root, values=["blue", "red"], textvariable=color, state="readonly").pack()
    ttk.Button(root, text="使用游戏区域", command=use_viewport).pack(side="left")
    def finish():
        profile["selfPhaseColor"] = color.get(); save()
    ttk.Button(root, text="保存校准", command=finish).pack(side="right")
    canvas.bind("<ButtonPress-1>", press); canvas.bind("<ButtonRelease-1>", release)
    render(); root.mainloop()

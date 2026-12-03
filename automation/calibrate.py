import json
from pathlib import Path


def calibrate(image, profile, destination):
    """One-time emulator layout editor. Coordinates are viewport-relative, never global pixels."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    from PIL import Image, ImageTk
    import cv2
    from .layout import detect_layout, render_layout

    original = image
    viewport_image = image
    root = tk.Tk(); root.title("GetDeck 模拟器区域校准")
    scale = min(1200 / image.shape[1], 740 / image.shape[0], 1)
    selected = tk.StringVar(value="viewport")
    keys = ["viewport"] + list(profile["regions"]) + list(profile["points"])
    ttk.Label(root, text="只需框选游戏画面并点“使用游戏区域”；程序自动定位其余区域，预览后保存。偏差区域可从下拉框选择调整。").pack()
    status = tk.StringVar(value="橙色：模板推算；绿色：画面定位；青色：手动调整。")
    ttk.Label(root, textvariable=status, wraplength=1100).pack()
    reviewed = tk.BooleanVar(value=False)
    picker = ttk.Combobox(root, values=keys, textvariable=selected, state="readonly")
    picker.pack(fill="x")
    canvas = tk.Canvas(root); canvas.pack()
    photo, start, last, drawn = None, None, None, None
    touched = set()
    viewport_applied = False

    def render():
        nonlocal photo, scale
        scale = min(1200 / viewport_image.shape[1], 740 / viewport_image.shape[0], 1)
        preview = render_layout(viewport_image, profile, show_auxiliary=selected.get() in ("detail", "dialog")) if viewport_applied else viewport_image
        im = Image.fromarray(cv2.cvtColor(preview, cv2.COLOR_BGR2RGB))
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
        if key == "viewport" and viewport_applied:
            messagebox.showinfo("重新框选", "请点“重选游戏区域”返回原图"); return
        if drawn: canvas.delete(drawn)
        if key in profile["points"]:
            profile["points"][key] = [max(0, min(1, e.x / w)), max(0, min(1, e.y / h))]
            drawn = canvas.create_oval(e.x - 5, e.y - 5, e.x + 5, e.y + 5, outline="red", width=3)
        else:
            if x2 - x1 < 5 or y2 - y1 < 5: return
            last = [x1 / w, y1 / h, x2 / w, y2 / h]
            if key != "viewport": profile["regions"][key] = last
            drawn = canvas.create_rectangle(x1, y1, x2, y2, outline="red", width=3)
        touched.add(key)
        reviewed.set(False)
        if key != "viewport" and "layout" in profile:
            profile["layout"]["items"][key] = {"source": "manual", "confidence": 1.0}
            render()

    def use_viewport():
        nonlocal viewport_image, viewport_applied, profile
        if selected.get() != "viewport" or last is None: return
        if viewport_applied: return
        l, t, r, b = last
        profile["viewport"] = last
        viewport_image = original[round(t * original.shape[0]):round(b * original.shape[0]), round(l * original.shape[1]):round(r * original.shape[1])]
        profile["referenceSize"] = [viewport_image.shape[1], viewport_image.shape[0]]
        status.set("正在自动定位 LP、阶段按钮和卡片区域……")
        root.update_idletasks()
        try:
            profile = detect_layout(viewport_image, profile)
        except Exception as error:
            messagebox.showerror("区域无效", str(error)); reset_viewport(); return
        touched.clear(); touched.add("viewport")
        if profile["layout"]["landscape"]:
            touched.update(profile["regions"]); touched.update(profile["points"])
        viewport_applied = True
        reviewed.set(False)
        detected = sum(v["source"] != "template" for v in profile["layout"]["items"].values())
        status.set(f"已自动生成布局，{detected} 项有画面证据。橙色为模板推算，请核对后保存。"
                   if profile["layout"]["landscape"] else "非标准横屏：请手动调整其余区域，再保存。")
        selected.set("hand"); render()

    def reset_viewport():
        nonlocal viewport_image, viewport_applied, last, start
        viewport_image = original
        viewport_applied = False
        last = start = None
        touched.clear(); reviewed.set(False)
        selected.set("viewport")
        status.set("请框选完整游戏画面，排除模拟器边框和工具栏。")
        render()

    def save():
        if not viewport_applied:
            messagebox.showerror("尚未完成", "请先框选并使用游戏区域"); return
        required = set(keys) - {"detail"}
        if not required.issubset(touched):
            messagebox.showerror("尚未完成", "还需校准：" + ", ".join(sorted(required - touched))); return
        if not reviewed.get():
            messagebox.showinfo("检查预览", "请先核对预览区域，并勾选下方的布局确认项"); return
        profile["calibrated"] = True
        profile["layout"]["reviewed"] = True
        target = Path(destination); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        root.destroy()

    color = tk.StringVar(value=profile["selfPhaseColor"])
    ttk.Label(root, text="己方回合阶段按钮颜色（需要对照实际画面）").pack()
    ttk.Combobox(root, values=["blue", "red"], textvariable=color, state="readonly").pack()
    ttk.Checkbutton(root, text="已核对预览，区域和控制点位置正确", variable=reviewed).pack()
    ttk.Button(root, text="使用游戏区域", command=use_viewport).pack(side="left")
    ttk.Button(root, text="重选游戏区域", command=reset_viewport).pack(side="left")
    def finish():
        profile["selfPhaseColor"] = color.get(); save()
    ttk.Button(root, text="保存校准", command=finish).pack(side="right")
    canvas.bind("<ButtonPress-1>", press); canvas.bind("<ButtonRelease-1>", release)
    picker.bind("<<ComboboxSelected>>", lambda _: render())
    render(); root.mainloop()

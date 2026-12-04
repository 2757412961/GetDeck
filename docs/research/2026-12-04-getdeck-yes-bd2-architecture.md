# GetDeck 与 YES-BD2 的桌面自动化架构对比

2026-12-04。对照 GetDeck `6b275be` 与 YES-BD2 `9aaa9d1` 的源码。本文是架构评估，模拟器兼容性和实际截图延迟仍待测量。 [YES-BD2 对照版本][bd]

## 自动打牌架构与技术选型

| 维度 | GetDeck | YES-BD2 |
| --- | --- | --- |
| 目标与控制方式 | 面向 Master Duel 模拟器，试点是固定霍普 FTK。Python 从可见画面重建局面、核对提示和菜单，Node 策略返回语义动作，执行并观察实际结果后才推进。 [运行循环](../../automation/runtime.py)、[策略契约](../../strategy/README.md) | 面向棕色尘埃 2 的 Windows 原生客户端。Python 入口把配置交给 `ok-script`，注册日常、周常等任务，由批任务串联。 [入口][bd-main]、[配置][bd-config]、[批任务][bd-task] |
| 视觉与数据 | OpenCV、YOLO ONNX/CPU、RapidOCR。复用 Node/Rust WASM 做卡图哈希匹配，Tracker 追踪卡实例，百鸽 MCP 补充可见卡片资料。 [视觉](../../automation/vision.py)、[跟踪](../../automation/tracker.py)、[卡片资料](../../automation/card_knowledge.py) | `ok-script[ocr,qt]`、ONNX OCR、模板匹配。任务按屏幕文字及模板定位控件。 [依赖][bd-deps]、[配置][bd-config] |
| 截图 | 用 Win32 取得客户区和桌面原点，按校准裁取游戏区域。`mss` 读取该桌面矩形的可见像素。 [窗口层](../../automation/window.py) | 配置 `WGC`、`BitBlt_RenderFull` 和 `ForegroundBitBlt`。前两种针对窗口，后者读桌面 DC。另处理空白帧、窗口重建和缩放、HDR 像素转换。 [配置][bd-config]、[WGC 兼容][bd-wgc]、[HDR][bd-hdr]、[GDI][bd-gdi] |
| 输入 | PyAutoGUI 点击桌面坐标。执行前检查 F8、窗口焦点、几何和点击范围，菜单与结果由执行器核对。 [窗口层](../../automation/window.py)、[执行器](../../automation/executor.py) | `BD2Interaction` 统一交互和加锁。常规点击默认移动会话光标，并投递按下/释放窗口消息。相对鼠标移动另用 `SendInput`。 [交互实现][bd-input] |
| 桌面与分发 | PySide6 GUI 和 CLI，PyInstaller 随 EXE 打包 Node、模型和 WASM。实时模式使用当前交互桌面。 [使用说明](../../automation/README.md)、[打包配置](../../automation/GetDeck.spec) | 基于 `ok-script` 的 Qt 工具。桌面分身由 C# 查看器连接本机 RDP Child Session，识别和输入进程在子会话内运行。项目文档要求 Windows 专业版，首次需设置。 [项目说明][bd-readme]、[分身协调][bd-clone]、[查看器][bd-viewer]、[安装][bd-setup] |

对 GetDeck，最适合复用的是窗口采集、交互与会话之间的接口边界。当前策略需要根据阶段、提示来源、菜单和动作结果判断下一步，窗口层换后端可以保留这条证据链。 [规则检查](../../automation/duel_rules.py)、[执行器](../../automation/executor.py)

## 截图、输入与桌面会话可行性

| 用户目标 | 推荐做法 | 验收条件 |
| --- | --- | --- |
| 切到控制台或让另一窗口覆盖模拟器时还能观察 | 首先试用按 `HWND` 取帧的 WGC。Win32 `CreateForWindow` 从 Windows 10 1903 起提供；实际支持随目标窗口、系统和设备而异。 [Microsoft 窗口捕获][ms-window]、[帧采集][ms-capture] | 目标模拟器在失焦、无遮挡及部分/完全遮挡时，仍返回可用且更新的正确游戏画面；暂停、最小化、打不开、黑帧或超时有明确状态。 |
| 保留现有前台截图兼容性 | `mss` 保留为前台可见区域后端。窗口 BitBlt/PrintWindow 作为可选补充，由模拟器实测决定是否加入。桌面 BitBlt 与 `mss` 都有桌面可见内容约束。 [Microsoft BitBlt][ms-bitblt]、[BD2 GDI][bd-gdi] | 后端回退可见；失焦或不可确认画面来源时等待，切换后先重新观察；执行中的无效帧中止当前动作。 |
| 点击时照常使用主桌面 | 模拟器和 GetDeck 执行进程一起放入本机 Child Session，主会话显示进度并提供停止入口。Windows 支持一个活动且已连接的子会话，父会话结束时子会话随之结束。 [Microsoft Child Sessions][ms-child]、[BD2 分身协调][bd-clone] | 子会话内模拟器能启动、渲染并接收点击，主桌面鼠标保持可用；测量查看器最小化与断开时的行为，并验证主界面可以停止子会话中的执行。 |

### GetDeck 接入点

1. `GameWindow` 继续持有窗口身份和几何映射，把采集与点击分别委托给后端。WGC 通过一个会话持续取帧，搭配帧时间、内容尺寸和来源。把窗口图像裁成现有 `viewport` 的 BGR 客户区画面，覆盖 GUI 获取画面、CLI `capture`、观察循环和执行器复拍。 [窗口层](../../automation/window.py)、[GUI](../../automation/desktop.py)、[CLI](../../automation/__main__.py)、[运行循环](../../automation/runtime.py)、[执行器](../../automation/executor.py)
2. 将取消、F8、目标有效性和采集条件，与点击前的焦点、校准尺寸、几何检查分开。在 WGC 观察模式取消运行循环的前台等待。在执行模式把点击绑定到产生判断的帧与几何，并核验点击像素下方的真实目标窗口或渲染子窗口。窗口移动、DPI 变化或帧过期时重新取证。验证多屏缩放、标题栏与边框偏移、客户区大小和落点是否一致。 [现有焦点与几何检查](../../automation/window.py)、[当前前台等待与尺寸匹配](../../automation/runtime.py)
3. 首轮保留前台 PyAutoGUI。`PostMessage` 是否能驱动模拟器渲染子窗由实测决定；YES-BD2 的常规点击也默认移动会话光标。Windows `SendInput` 把事件送入输入流且受 UIPI 约束，换成它仍使用当前会话输入。 [BD2 交互][bd-input]、[Microsoft SendInput][ms-input]
4. 将分身作为后续可选功能。YES-BD2 的默认设置启用 Child Session，并保留常规 RDP 主机设置。实测目标模拟器在子会话内的 GPU/渲染后端、窗口枚举、帧更新、点击确认、F8 和中止机制。普通桌面先验收实时观察和单步输入，整局仍需以实战记录验证。 [GetDeck 验证现状](../../automation/README.md)、[BD2 分身设置][bd-setup]

**建议顺序**：WGC 观察原型 → 选用稳定的前台后端做实战动作确认 → 有主桌面并行使用需求时验证 Child Session。首轮对照同一窗口在前台、遮挡、失焦及调整 DPI 后的帧尺寸、有效帧率、延迟和识别结果，并验证 GUI 与 EXE 的依赖打包。通过独立实现复用架构思路，YES-BD2 主仓库标示 GPL-3.0。 [打包配置](../../automation/GetDeck.spec)、[YES-BD2 许可证][bd-license]

[bd]: https://github.com/nobell001/YES-BD2/tree/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137
[bd-main]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/main.py
[bd-task]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/tasks/DailyBatchTask.py
[bd-config]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/config.py#L124-L153
[bd-deps]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/pyproject.toml
[bd-wgc]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/compat/windows_graphics.py
[bd-hdr]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/capture/hdr_wgc.py
[bd-gdi]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/compat/bitblt_gdi.py
[bd-input]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/interaction/BD2Interaction.py
[bd-readme]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/README.md
[bd-clone]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/src/utils/clone_desktop.py
[bd-viewer]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/tools/clone_desktop/CloneDesktop.cs
[bd-setup]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/tools/clone_desktop/setup.ps1
[bd-license]: https://github.com/nobell001/YES-BD2/blob/9aaa9d1332b56d4f28c5341b4bbeeea2bd79d137/LICENSE
[ms-window]: https://learn.microsoft.com/en-us/windows/win32/api/windows.graphics.capture.interop/nf-windows-graphics-capture-interop-igraphicscaptureiteminterop-createforwindow
[ms-capture]: https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture
[ms-bitblt]: https://learn.microsoft.com/en-us/windows/win32/api/wingdi/nf-wingdi-bitblt
[ms-input]: https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput
[ms-child]: https://learn.microsoft.com/en-us/windows/win32/termserv/child-sessions

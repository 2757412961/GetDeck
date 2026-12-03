import copy
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, Slot, QTimer
from PySide6.QtGui import QFont, QFontDatabase, QColor, QCloseEvent
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QListWidget, QPlainTextEdit, QFileDialog, QGroupBox, QAbstractItemView,
)

from .config import ROOT, load_profile, validate_profile
from .layout import detect_layout, unverified_targets
from .desktop_model import CalibrationModel
from .desktop_view import BoardView
from .desktop_workers import TaskThread, SessionThread
from .presentation import REGIONS, STEPS, PHASES, label_step, event_text

STYLE = """
QMainWindow, QWidget { background: #111722; color: #dce5f3; font-size: 13px; }
QLabel#brand { font-size: 24px; font-weight: 700; color: #f5f8ff; }
QLabel#muted { color: #8e9db4; }
QLabel#status { background: #203247; color: #87c7ff; border-radius: 8px; padding: 7px 14px; }
QPushButton { background: #253247; border: 1px solid #35465f; border-radius: 6px; padding: 7px 12px; }
QPushButton:hover { background: #324660; }
QPushButton:disabled { color: #607087; background: #1a2331; border-color: #253044; }
QPushButton#primary { background: #2464c4; border-color: #4185e8; color: white; }
QPushButton#stop { background: #592e36; border-color: #8d4452; color: #ffb0b4; }
QPushButton#primary:disabled, QPushButton#stop:disabled { background: #1a2331; border-color: #253044; color: #607087; }
QComboBox { background: #1b2637; border: 1px solid #35465f; padding: 6px; border-radius: 5px; }
QGroupBox { border: 1px solid #2b394e; border-radius: 8px; margin-top: 13px; padding: 12px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; color: #aebed4; }
QTableWidget, QListWidget, QPlainTextEdit { background: #151e2c; border: 1px solid #2b394e; border-radius: 5px; }
QTableWidget::item, QListWidget::item { padding: 5px; }
QHeaderView::section { background: #1c2a3e; color: #97acc8; border: 0; padding: 5px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #1c2636; color: #9fb1c9; padding: 7px 12px; }
QTabBar::tab:selected { color: white; background: #2b4466; }
QSplitter::handle { background: #253247; }
"""


class ConsoleWindow(QMainWindow):
    def __init__(self, profile=None):
        super().__init__()
        self.setWindowTitle("GetDeck Local · 本地对局控制台")
        self.resize(1440, 940)
        self.setMinimumSize(1080, 760)
        self.model = CalibrationModel(profile)
        self.current_image = None; self.result = {}; self.session = None
        self.profile_path = ROOT / "automation/local/profile.json"
        self._threads = set(); self._closing = False; self._failed_session = False
        self._busy_tags = set(); self._last_log = None
        self.completed_steps = set()
        self._build()
        self.reviewed.setChecked(bool(self.model.profile.get("calibrated")))
        self._refresh_calibration()

    def _build(self):
        root = QWidget(); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(18, 14, 18, 14); outer.setSpacing(10)
        header = QHBoxLayout()
        brand = QLabel("GetDeck Local"); brand.setObjectName("brand"); header.addWidget(brand)
        subtitle = QLabel("本地识别 · 场面校准 · 霍普 FTK"); subtitle.setObjectName("muted"); header.addWidget(subtitle)
        header.addStretch(); self.status = QLabel("未连接 · 仅观察"); self.status.setObjectName("status"); header.addWidget(self.status)
        outer.addLayout(header)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("模拟器"))
        self.windows = QComboBox(); self.windows.setMinimumWidth(230); self.windows.addItem("请选择目标窗口", None); controls.addWidget(self.windows, 1)
        self.refresh_button = self._button("刷新窗口", self.refresh_windows, controls)
        self.capture_button = self._button("获取窗口画面", self.capture_window, controls)
        self.open_button = self._button("打开截图", self.open_image, controls)
        self.load_button = self._button("载入校准", self.load_calibration, controls)
        outer.addLayout(controls)
        actions = QHBoxLayout()
        self.observe_button = self._button("开始观察", lambda: self.start_session(False), actions, "primary")
        self.execute_button = self._button("启用执行", lambda: self.start_session(True), actions)
        self.pause_button = self._button("暂停", self.pause_session, actions)
        self.pause_button.setToolTip("仅在安全边界暂停；执行动作中暂停会中止流程，需人工检查")
        self.stop_button = self._button("停止 · F8", self.stop_session, actions, "stop")
        actions.addStretch()
        self.hud = QLabel("回合 —    阶段 —    我方 LP —    对方 LP —"); actions.addWidget(self.hud)
        outer.addLayout(actions)
        self.notice = QLabel("请选择模拟器，或打开截图进行离线校准。程序不会自动启动鼠标操作。")
        self.notice.setWordWrap(True); self.notice.setObjectName("muted"); outer.addWidget(self.notice)

        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        preview = QWidget(); preview_layout = QVBoxLayout(preview); preview_layout.setContentsMargins(0, 0, 8, 0)
        tools = QHBoxLayout()
        self.viewport_button = self._button("框选游戏画面", self.select_viewport, tools)
        self.layout_button = self._button("自动定位", self.auto_layout, tools)
        self.analyze_button = self._button("识别当前画面", self.analyze_image, tools)
        self._button("适应窗口", lambda: self.view.fit_image(), tools)
        tools.addStretch()
        self.grid_toggle = QCheckBox("格子"); self.grid_toggle.setChecked(True)
        self.grid_toggle.setToolTip("绿色实线：实际边缘；青色虚线：拟合；黄色实线：手动校准")
        self.cards_toggle = QCheckBox("卡框"); self.cards_toggle.setChecked(True)
        self.names_toggle = QCheckBox("卡名")
        for toggle in (self.grid_toggle, self.cards_toggle, self.names_toggle):
            tools.addWidget(toggle); toggle.toggled.connect(self.update_overlays)
        preview_layout.addLayout(tools)
        self.view = BoardView(); self.view.set_mode("browse")
        self.view.rectangle_selected.connect(self.on_rectangle)
        self.view.point_selected.connect(self.on_point)
        self.view.slot_changed.connect(self.on_slot, Qt.ConnectionType.QueuedConnection)
        self.view.card_selected.connect(self.show_card)
        preview_layout.addWidget(self.view, 1)
        self.image_info = QLabel("尚无画面  ·  滚轮缩放，浏览模式可拖动画面")
        self.image_info.setObjectName("muted"); preview_layout.addWidget(self.image_info)
        horizontal.addWidget(preview)

        side = QWidget(); side.setMinimumWidth(310); side.setMaximumWidth(440)
        side_layout = QVBoxLayout(side); side_layout.setContentsMargins(8, 0, 0, 0)
        calibration = QGroupBox("校准与编辑"); cal_layout = QVBoxLayout(calibration)
        self.cal_status = QLabel(); self.cal_status.setWordWrap(True); cal_layout.addWidget(self.cal_status)
        self.target = QComboBox()
        for key in (*self.model.profile["points"], *self.model.profile["regions"]): self.target.addItem(REGIONS.get(key, key), key)
        cal_layout.addWidget(self.target)
        row = QHBoxLayout()
        self.mode = QComboBox()
        for name, key in (("浏览", "browse"), ("框选区域", "region"), ("设置点击点", "point"), ("拖动格子", "slots")):
            self.mode.addItem(name, key)
        row.addWidget(self.mode)
        self.phase_color = QComboBox(); self.phase_color.addItem("己方阶段：蓝色", "blue"); self.phase_color.addItem("己方阶段：红色", "red")
        self.phase_color.setCurrentIndex(0 if self.model.profile["selfPhaseColor"] == "blue" else 1)
        row.addWidget(self.phase_color); cal_layout.addLayout(row)
        self.reviewed = QCheckBox("已核对格子与点击位置"); cal_layout.addWidget(self.reviewed)
        self.save_button = self._button("保存校准", self.save_calibration, cal_layout)
        side_layout.addWidget(calibration)
        self.mode.currentIndexChanged.connect(self.edit_mode_changed)
        self.target.currentIndexChanged.connect(self.edit_mode_changed)
        self.phase_color.currentIndexChanged.connect(self.change_phase_color)
        self.reviewed.toggled.connect(self._refresh_buttons)
        self.tabs = QTabWidget()
        self.tables = []
        for name in ("我方", "对方", "共享 / 未知"):
            table = QTableWidget(0, 3); table.setHorizontalHeaderLabels(["区域", "卡片", "状态"])
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            table.verticalHeader().setVisible(False); table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.cellClicked.connect(self.table_card_clicked)
            self.tabs.addTab(table, name); self.tables.append(table)
        self.tabs.setMinimumHeight(145); side_layout.addWidget(self.tabs, 1)
        self.tabs.setToolTip("只列出检测到的卡片；空列表不能证明该区域为空")
        self.card_detail = QLabel("点选卡框或列表查看识别详情。未知身份不会自动填入卡名。")
        self.card_detail.setWordWrap(True); self.card_detail.setObjectName("muted"); side_layout.addWidget(self.card_detail)
        side_layout.addWidget(QLabel("固定路线 · 霍普 FTK"))
        self.steps = QListWidget()
        for index, (_, title) in enumerate(STEPS, 1):
            self.steps.addItem(f"{index:02d}  {title}")
            self.steps.item(index - 1).setForeground(QColor("#94a7c1"))
        self.steps.setMaximumHeight(170); side_layout.addWidget(self.steps)
        horizontal.addWidget(side); horizontal.setStretchFactor(0, 1); horizontal.setSizes([1000, 360])
        vertical.addWidget(horizontal)
        log_box = QGroupBox("操作记录"); log_layout = QVBoxLayout(log_box)
        self.logs = QPlainTextEdit(); self.logs.setReadOnly(True); self.logs.setMaximumBlockCount(400); log_layout.addWidget(self.logs)
        vertical.addWidget(log_box); vertical.setSizes([660, 150]); outer.addWidget(vertical, 1)
        self.windows.currentIndexChanged.connect(self._refresh_buttons)

    def _button(self, text, callback, layout, name=None):
        button = QPushButton(text)
        if name: button.setObjectName(name)
        button.clicked.connect(callback); layout.addWidget(button)
        return button

    def log(self, message):
        if message != self._last_log:
            self.logs.appendPlainText(time.strftime("%H:%M:%S") + "  " + message)
            self._last_log = message

    def _task(self, tag, function):
        if self._busy_tags or self.session is not None:
            return
        self._busy_tags.add(tag); self._refresh_buttons()
        task = TaskThread(tag, function, self)
        task.result.connect(self.task_result); task.failed.connect(self.task_failed); task.finished.connect(self.thread_finished)
        self._threads.add(task); task.start()

    def refresh_windows(self):
        from .window import list_windows
        self._task("windows", list_windows)

    def capture_window(self):
        target = self.windows.currentData()
        if not target: return
        self.status.setText("5 秒后获取画面")
        self.notice.setText("请在 5 秒内把目标模拟器切到前台。获取完成后可回到本控制台校准。")
        def capture():
            from .window import GameWindow
            window = GameWindow(target["title"], load_profile(), hwnd=target["hwnd"])
            time.sleep(5); window.guard(); return window.capture()
        self._task("capture", capture)

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开游戏截图", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path: self.open_image_path(path)

    def open_image_path(self, path, preserve_profile=False):
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.model.set_source(image, preserve_profile)
        self.reviewed.setChecked(bool(self.model.profile.get("calibrated")))
        self.result = {}; self.current_image = self.model.image
        self.mode.setCurrentIndex(0)
        self.view.set_mode("browse"); self.view.set_frame(self.current_image, self.model.profile, {})
        self.status.setText("离线截图 · 不执行")
        self.notice.setText("离线模式：可以框选游戏画面、调整格子或识别当前截图；不会发送鼠标操作。")
        self.image_info.setText(f"{Path(path).name}  ·  {image.shape[1]} × {image.shape[0]}  ·  离线校准")
        self.log("已打开截图：" + Path(path).name); self._refresh_calibration()

    def select_viewport(self):
        if self.model.source is None: return
        self.view.set_frame(self.model.source, {}, {})
        self.view.set_mode("viewport"); self.notice.setText("在完整截图上拖出游戏画面范围，松开后自动定位。")

    def auto_layout(self):
        if self.model.image is None: return
        image, profile = self.model.image.copy(), copy.deepcopy(self.model.profile)
        self.status.setText("正在定位格子")
        self._task("layout", lambda: detect_layout(image, profile))

    def analyze_image(self):
        if self.model.image is None: return
        image, profile = self.model.image.copy(), copy.deepcopy(self.model.profile)
        self.status.setText("正在识别画面")
        def analyze():
            from .vision import Vision
            vision = Vision(profile)
            try: return image, vision.analyze(image)
            finally: vision.close()
        self._task("analyze", analyze)

    @Slot(str, object)
    def task_result(self, tag, value):
        if self._closing: return
        if tag == "windows":
            previous = self.windows.currentData()
            self.windows.clear(); self.windows.addItem("请选择目标窗口", None)
            for target in value:
                if target["title"] != self.windowTitle(): self.windows.addItem(target["title"], target)
            if previous:
                for index in range(1, self.windows.count()):
                    if self.windows.itemData(index)["hwnd"] == previous["hwnd"]: self.windows.setCurrentIndex(index); break
            self.log(f"已找到 {self.windows.count() - 1} 个可选窗口")
        elif tag == "capture":
            self.model.set_source(value, preserve_profile=True)
            self.reviewed.setChecked(bool(self.model.profile.get("calibrated")))
            self.current_image = self.model.image; self.result = {}
            self.mode.setCurrentIndex(0)
            self.view.set_mode("browse"); self.view.set_frame(self.current_image, self.model.profile, {})
            self.status.setText("窗口画面已获取"); self.log("已获取模拟器画面，可开始框选与校准")
            self.notice.setText("已获取窗口画面，请框选游戏区域并核对格子与点击位置。")
        elif tag == "layout":
            self.model.profile = validate_profile(value); self.current_image = self.model.image; self.result = {}
            self.reviewed.setChecked(False)
            self.view.set_frame(self.current_image, self.model.profile, {})
            pending = unverified_targets(self.model.profile)
            if pending:
                self.target.setCurrentIndex(self.target.findData(pending[0]))
                self.mode.setCurrentIndex(self.mode.findData("point" if pending[0] in self.model.profile["points"] else "region"))
            else: self.mode.setCurrentIndex(0)
            self.edit_mode_changed()
            self.status.setText("定位完成 · 请核对")
            grid = value.get("layout", {}).get("grid", {})
            self.log(f"已生成布局：实际边缘锚点 {len(grid.get('anchors', []))} 个；虚线格子仍需核对")
        elif tag == "analyze":
            self.on_frame(*value); self.status.setText("离线识别完成")
            self.log("已更新卡片与双方场面；未知项保留未知")
        self._refresh_calibration()

    @Slot(str, str)
    def task_failed(self, tag, message):
        if self._closing: return
        self.status.setText("需要检查"); self.notice.setText(message); self.log("未完成：" + message)

    @Slot()
    def thread_finished(self):
        thread = self.sender()
        self._threads.discard(thread)
        if isinstance(thread, TaskThread): self._busy_tags.discard(thread.tag)
        if thread is self.session:
            self.session = None
            self.pause_button.setText("暂停")
            if not self._failed_session and self.status.text() not in ("对局完成", "需要检查"):
                self.status.setText("已停止")
        thread.deleteLater(); self._refresh_buttons()
        if self._closing and not self._threads: QTimer.singleShot(0, self.close)

    @Slot(str, object)
    def on_rectangle(self, mode, rect):
        try:
            if mode == "viewport":
                self.model.set_viewport(rect); self.auto_layout()
            else:
                key = self.target.currentData()
                if key not in self.model.profile["regions"]:
                    self.notice.setText("当前目标是点击点，请切换到“设置点击点”。"); return
                self.model.set_region(key, rect); self.after_edit()
        except (ValueError, KeyError) as error: self.task_failed("edit", str(error))

    @Slot(str, object)
    def on_point(self, key, point):
        if key not in self.model.profile["points"]:
            self.notice.setText("当前目标是区域，请使用“框选区域”。"); return
        self.model.set_point(key, point); self.after_edit()

    @Slot(object)
    def on_slot(self, change):
        try: self.model.move_slot(change); self.after_edit()
        except (ValueError, KeyError) as error:
            self.notice.setText("格子调整无效：" + str(error)); self.view.redraw()

    def after_edit(self):
        self.reviewed.setChecked(False)
        self.result = {}; self.view.result = {}
        self.view.profile = self.model.profile; self.view.redraw()
        for table in self.tables: table.setRowCount(0)
        self.notice.setText("校准已修改，请重新识别画面并保存核对结果。")
        self._refresh_calibration()

    def edit_mode_changed(self):
        if self.session is None:
            self.view.set_mode(self.mode.currentData(), self.target.currentData())

    def change_phase_color(self):
        if self.phase_color.currentData() != self.model.profile["selfPhaseColor"]:
            self.model.profile["selfPhaseColor"] = self.phase_color.currentData()
            self.model.invalidate(); self.reviewed.setChecked(False); self._refresh_calibration()

    def load_calibration(self):
        path, _ = QFileDialog.getOpenFileName(self, "载入校准", str(self.profile_path.parent), "校准配置 (*.json)")
        if path:
            try:
                self.model.profile = load_profile(path); self.profile_path = Path(path)
                if self.model.source is not None:
                    self.model.set_source(self.model.source, preserve_profile=True)
                self.phase_color.setCurrentIndex(self.phase_color.findData(self.model.profile["selfPhaseColor"]))
                if self.model.source is not None:
                    self.current_image = self.model.image; self.result = {}
                    self.view.set_frame(self.current_image, self.model.profile, {})
                self.reviewed.setChecked(self.model.profile.get("calibrated", False))
                self._refresh_calibration(); self.log("已载入校准：" + Path(path).name)
            except Exception as error: self.task_failed("profile", str(error))

    def save_calibration(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存校准或草稿", str(self.profile_path), "校准配置 (*.json)")
        if path:
            try:
                ready = self.model.save(path, self.reviewed.isChecked()); self.profile_path = Path(path)
                self.log("已保存可执行校准" if ready else "已保存布局草稿，仍需校准点击目标或核对位置")
                self._refresh_calibration()
            except Exception as error: self.task_failed("save", str(error))

    def update_overlays(self):
        self.view.show_grid = self.grid_toggle.isChecked(); self.view.show_cards = self.cards_toggle.isChecked()
        self.view.show_names = self.names_toggle.isChecked(); self.view.redraw()

    @Slot(object, object)
    def on_frame(self, image, result):
        if self._closing: return
        self.current_image, self.result = image, result
        self.view.set_frame(image, self.model.profile, result)
        hud = result.get("hud", {})
        phase = PHASES.get(hud.get("phase"), "未识别")
        self.hud.setText(f"回合 {hud.get('turnNumber') or '—'}    {phase}    我方 LP {hud.get('selfLp') if hud.get('selfLp') is not None else '—'}    对方 LP {hud.get('opponentLp') if hud.get('opponentLp') is not None else '—'}")
        self.image_info.setText(f"{image.shape[1]} × {image.shape[0]}  ·  {'实时画面' if self.session else '离线截图'}  ·  格子虚线为推算，卡框不代表身份已确认")
        groups = [[], [], []]
        for card in result.get("cards", []):
            controller = card.get("controller")
            groups[0 if controller == "self" else 1 if controller == "opponent" else 2].append(card)
        for table, cards in zip(self.tables, groups):
            table.setRowCount(len(cards))
            for row, card in enumerate(cards):
                for column, text in enumerate((REGIONS.get(card.get("region"), "未知"), card.get("name") or "身份未知", "已匹配" if card.get("cardId") is not None else "待确认")):
                    item = QTableWidgetItem(text); item.setData(Qt.ItemDataRole.UserRole, card)
                    if column == 2: item.setForeground(QColor("#7ee4ad" if card.get("cardId") is not None else "#ffbf75"))
                    table.setItem(row, column, item)

    @Slot(object)
    def show_card(self, card):
        candidates = "、".join(c.get("name", "未知") for c in card.get("candidates", [])[:3])
        self.card_detail.setText(f"{card.get('name') or '身份未知'}\n{REGIONS.get(card.get('region'), '区域未知')}\n" + ("候选：" + candidates if candidates else "当前没有可靠候选"))

    def table_card_clicked(self, row, column):
        self.show_card(self.sender().item(row, column).data(Qt.ItemDataRole.UserRole))

    def start_session(self, execute):
        target = self.windows.currentData()
        if not target or self._threads: return
        if execute and (not self.model.profile.get("calibrated") or not self.reviewed.isChecked() or unverified_targets(self.model.profile)):
            self.notice.setText("执行前请补齐点击目标并保存已核对的校准配置。"); return
        self.mode.setCurrentIndex(0); self.view.set_mode("browse")
        self._failed_session = False
        self.completed_steps.clear()
        for index, (_, title) in enumerate(STEPS):
            self.steps.item(index).setText(f"{index + 1:02d}  {title}")
            self.steps.item(index).setForeground(QColor("#94a7c1"))
        self.session = SessionThread(self.model.profile, target, ROOT / "automation/local/desktop-run", execute, self)
        self.session.frame.connect(self.on_frame); self.session.event.connect(self.on_event)
        self.session.failed.connect(self.session_failed); self.session.finished.connect(self.thread_finished)
        self._threads.add(self.session)
        self.status.setText("初始化引擎 · " + ("执行模式" if execute else "仅观察"))
        self.notice.setText("初始化后请将模拟器切回前台。F8 可停止；窗口失焦时不会继续点击。")
        self.log("启动" + ("执行" if execute else "观察") + "：" + target["title"])
        self._refresh_buttons(); self.session.start()

    def pause_session(self):
        if not self.session: return
        if self.session.control.paused.is_set():
            self.session.control.resume(); self.pause_button.setText("暂停")
            self.notice.setText("继续前会重新读取画面，请切回模拟器。")
        elif self.session.control.pause():
            self.pause_button.setText("继续"); self.status.setText("正在暂停")
        else:
            self.status.setText("正在中止动作"); self.notice.setText(self.session.control.reason)

    def stop_session(self):
        if self.session:
            self.session.control.stop(); self.status.setText("正在停止")

    @Slot(object)
    def on_event(self, event):
        if self._closing: return
        self.log(event_text(event))
        if event.get("status") == "wait" and event.get("reason"):
            self.notice.setText(event["reason"])
        key = event.get("event")
        if key == "waiting-focus": self.status.setText("等待模拟器前台")
        elif key == "paused": self.status.setText("已暂停")
        elif key == "stopped": self.status.setText("已停止"); self.notice.setText(event.get("reason", "已停止"))
        elif key in ("focused", "ready", "resumed"):
            self.status.setText("自动执行中" if self.session and self.session.execute else "仅观察中")
        elif key == "countdown": self.status.setText(f"{event['seconds']} 秒后开始")
        if "decision" in event:
            d = event["decision"]; current = event.get("step")
            self.notice.setText(event_text(event))
            if d["status"] == "confirmed":
                key = d.get("ruleId", "").split(":")[-1]
                self.completed_steps.add(key)
                for index, (step, title) in enumerate(STEPS):
                    if step == key:
                        self.steps.item(index).setText("✓  " + title)
                        self.steps.item(index).setForeground(QColor("#79dfaa"))
            self.steps.setCurrentRow(next((i for i, (k, _) in enumerate(STEPS) if k == current), -1))
            if d["status"] == "complete": self.status.setText("对局完成")
            elif d["status"] in ("paused", "unsupported"): self.status.setText("需要检查")

    @Slot(str)
    def session_failed(self, message):
        if self._closing: return
        self._failed_session = True; self.status.setText("需要检查"); self.notice.setText(message); self.log("已停止：" + message)

    def _refresh_calibration(self):
        pending = unverified_targets(self.model.profile)
        if pending:
            self.cal_status.setText("待校准：" + "、".join(REGIONS[k] for k in pending))
        else:
            self.cal_status.setText("校准已保存，可启用执行" if self.model.profile.get("calibrated") else "点击目标已定位，核对后保存即可")
        self._refresh_buttons()

    def _refresh_buttons(self):
        if not hasattr(self, "execute_button"): return
        active = self.session is not None; busy = bool(self._busy_tags); idle = not active and not busy and not self._closing
        target = self.windows.currentData() is not None
        self.observe_button.setEnabled(idle and target)
        self.execute_button.setEnabled(idle and target and self.reviewed.isChecked() and bool(self.model.profile.get("calibrated")) and not unverified_targets(self.model.profile))
        self.pause_button.setEnabled(active and not self._closing); self.stop_button.setEnabled(active)
        for widget in (self.windows, self.refresh_button, self.open_button, self.load_button, self.mode, self.target, self.phase_color, self.reviewed): widget.setEnabled(idle)
        self.capture_button.setEnabled(idle and target)
        for widget in (self.viewport_button, self.layout_button, self.analyze_button, self.save_button): widget.setEnabled(idle and self.model.source is not None)

    def closeEvent(self, event: QCloseEvent):
        if self._threads:
            self._closing = True
            if self.session: self.session.control.stop("关闭控制台")
            for thread in self._threads:
                if isinstance(thread, TaskThread): thread.requestInterruption()
            self.status.setText("正在关闭后台任务…"); self._refresh_buttons(); event.ignore()
        else:
            event.accept()


def configure_application(application):
    # Windows' offscreen Qt plugin has no system font discovery; load installed fonts for rendering/tests.
    if not QFontDatabase.families():
        for filename in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf"):
            font = Path("C:/Windows/Fonts") / filename
            if font.exists(): QFontDatabase.addApplicationFont(str(font))
    application.setStyle("Fusion")
    application.setFont(QFont("Microsoft YaHei UI", 9))
    application.setStyleSheet(STYLE)


def launch(image=None, profile=None):
    application = QApplication.instance() or QApplication([])
    configure_application(application)
    value = load_profile(profile) if profile else None
    window = ConsoleWindow(value)
    if profile: window.profile_path = Path(profile)
    if image: window.open_image_path(image, preserve_profile=bool(profile))
    window.show()
    QTimer.singleShot(0, window.refresh_windows)
    return application.exec()

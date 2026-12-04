import json
import copy
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, Slot, QTimer, QUrl
from PySide6.QtGui import QImage, QPixmap, QDesktopServices, QFont, QFontDatabase, QColor, QCloseEvent
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QListWidget, QPlainTextEdit, QFileDialog, QGroupBox, QAbstractItemView, QScrollArea,
)

from .config import DATA_DIR, load_profile, validate_profile
from .layout import detect_layout, unverified_targets
from .routes import DEFAULT_ROUTE
from .session import calibration_issue, new_run_directory
from .desktop_model import CalibrationModel
from .desktop_view import BoardView
from .desktop_workers import TaskThread, SessionThread
from .presentation import REGIONS, STEPS, PHASES, label_step, event_text

STYLE = """
QWidget { color: #dce6f2; font-size: 13px; font-family: 'Microsoft YaHei UI'; }
QMainWindow, QWidget#root { background: #0c1320; }
QLabel { background: transparent; }
QLabel#brand { font-size: 25px; font-weight: 700; color: #f3f7ff; }
QLabel#muted { color: #8295ad; }
QLabel#section { font-size: 16px; font-weight: 600; color: #edf4ff; }
QLabel#status { background: #17362f; color: #77dfbb; border: 1px solid #245549; border-radius: 13px; padding: 7px 16px; }
QLabel#notice { background: #172b42; color: #b5d5f7; border: 1px solid #28425f; border-radius: 8px; padding: 10px 14px; }
QLabel#hud { background: #121e30; color: #aabfd8; border-radius: 6px; padding: 10px; }
QGroupBox { background: #131f30; border: 1px solid #26364b; border-radius: 10px; margin-top: 0; padding: 0; }
QGroupBox#step { background: #152438; border: 1px solid #2b405b; padding: 6px 10px; }
QScrollArea { background: transparent; border: none; }
QWidget#calibrationEditor { background: #131f30; }
QPushButton { background: #203149; border: 1px solid #334a65; border-radius: 7px; padding: 8px 14px; font-weight: 500; }
QPushButton:hover { background: #2c4462; border-color: #6284ab; }
QPushButton:pressed { background: #152c45; }
QPushButton:disabled { color: #5a6d85; background: #182334; border-color: #25344a; }
QPushButton#primary { background: #4389ef; color: #ffffff; border-color: #66a1f5; }
QPushButton#primary:hover { background: #5a9afa; }
QPushButton#execute { background: #225f50; color: #b5f4dc; border-color: #398a73; }
QPushButton#stop { background: #38252f; border-color: #62404e; color: #f2abb6; }
QPushButton#primary:disabled, QPushButton#execute:disabled, QPushButton#stop:disabled { background: #182334; border-color: #25344a; color: #5a6d85; }
QPushButton#quiet { background: transparent; color: #9cb4d1; border-color: #2a405a; }
QComboBox { background: #0e1929; border: 1px solid #304760; padding: 8px 10px; border-radius: 6px; min-height: 18px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView { background: #1a2b41; selection-background-color: #30527a; }
QCheckBox { spacing: 7px; color: #a9bdd5; background: transparent; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 4px; border: 1px solid #526d8b; background: #0e1929; }
QCheckBox::indicator:checked { background: #4389ef; border-color: #72adff; image: none; }
QTableWidget, QListWidget, QPlainTextEdit { background: #101b2b; border: 1px solid #25364d; border-radius: 7px; alternate-background-color: #152337; }
QTableWidget::item, QListWidget::item { padding: 8px 4px; border-bottom: 1px solid #1d2d42; }
QTableWidget::item:selected, QListWidget::item:selected { background: #254364; color: #eaf4ff; }
QHeaderView::section { background: #192a40; color: #8fa8c7; border: 0; padding: 9px 4px; }
QTabWidget::pane { border: none; background: transparent; }
QTabBar::tab { background: transparent; color: #879ebc; padding: 10px 12px; border-bottom: 2px solid #25364b; }
QTabBar::tab:selected { color: #85b9ff; border-bottom: 2px solid #5c9df5; }
QTabBar::tab:hover { color: #d9eaff; }
QSplitter::handle { background: #0c1320; width: 10px; }
QScrollBar:vertical { background: #101b2b; width: 8px; }
QScrollBar::handle:vertical { background: #36516e; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QToolTip { background: #20344e; color: #e7f0fc; border: 1px solid #496586; padding: 6px; }
"""


class ConsoleWindow(QMainWindow):
    def __init__(self, profile=None):
        super().__init__()
        self.setWindowTitle("GetDeck Local · 本地对局控制台")
        self.resize(1440, 940)
        self.setMinimumSize(1080, 760)
        self.model = CalibrationModel(profile)
        self.current_image = None; self.result = {}; self.session = None
        self.profile_path = DATA_DIR / "profile.json"
        self._threads = set(); self._closing = False; self._failed_session = False
        self._busy_tags = set(); self._last_log = None
        self.completed_steps = set()
        self._build()
        self.reviewed.setChecked(bool(self.model.profile.get("calibrated")))
        self._refresh_calibration()

    def _build(self):
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(24, 20, 24, 18); outer.setSpacing(14)
        header = QHBoxLayout()
        titles = QVBoxLayout(); titles.setSpacing(3)
        brand = QLabel("GetDeck  /  对局工作台"); brand.setObjectName("brand"); titles.addWidget(brand)
        subtitle = QLabel(f"MASTER DUEL   ·   本地运行   ·   {DEFAULT_ROUTE['title']}"); subtitle.setObjectName("muted"); titles.addWidget(subtitle)
        header.addLayout(titles); header.addStretch()
        self.status = QLabel("未连接 · 仅观察"); self.status.setObjectName("status"); header.addWidget(self.status)
        outer.addLayout(header)

        workflow = QHBoxLayout(); workflow.setSpacing(12)
        self.workflow_details = []
        for title, detail in (("01   获取画面", "选择模拟器窗口，或导入游戏截图"),
                              ("02   校准牌桌", "框选游戏区域，核对双方场地"),
                              ("03   观察与执行", "先确认识别结果，再开始自动操作")):
            card = QGroupBox(); card.setObjectName("step"); box = QVBoxLayout(card); box.setSpacing(5)
            heading = QLabel(title); heading.setObjectName("section"); box.addWidget(heading)
            label = QLabel(detail); label.setObjectName("muted"); box.addWidget(label)
            self.workflow_details.append(label); workflow.addWidget(card, 1)
        pages = QTabWidget()
        self.pages = pages
        overview = QWidget()
        overview_layout = QVBoxLayout(overview)
        overview_layout.addLayout(workflow)
        self.readiness = QLabel()
        self.readiness.setWordWrap(True)
        self.readiness.setObjectName("notice")
        overview_layout.addWidget(self.readiness)
        self.home_state = QLabel("等待获取对局画面")
        self.home_state.setObjectName("hud")
        overview_layout.addWidget(self.home_state)
        self.route_layout = overview_layout
        self.previous_run = QLabel()
        self.previous_run.setWordWrap(True)
        overview_layout.addWidget(self.previous_run)
        self.evidence_button = self._button("查看上次运行截图", self.open_run_image, overview_layout, "quiet")
        self.refresh_run_history()
        pages.addTab(overview, "对局")

        source = QGroupBox(); controls = QHBoxLayout(source); controls.setContentsMargins(12, 10, 12, 10)
        controls.addWidget(QLabel("画面来源"))
        self.windows = QComboBox(); self.windows.setMinimumWidth(220); self.windows.addItem("选择模拟器窗口…", None); controls.addWidget(self.windows, 1)
        self.refresh_button = self._button("刷新", self.refresh_windows, controls, "quiet")
        self.capture_backend = QComboBox()
        self.capture_backend.addItem("窗口采集（WGC）", "wgc")
        self.capture_backend.addItem("前台兼容（mss）", "mss")
        self.capture_backend.setToolTip("用于获取画面和观察。自动打牌使用前台兼容模式。")
        controls.addWidget(self.capture_backend)
        self.capture_button = self._button("获取画面", self.capture_window, controls)
        self.open_button = self._button("导入截图", self.open_image, controls, "quiet")
        outer.addWidget(source)

        horizontal = QSplitter(Qt.Orientation.Horizontal); horizontal.setChildrenCollapsible(False)
        preview = QGroupBox(); preview_layout = QVBoxLayout(preview); preview_layout.setContentsMargins(14, 12, 14, 12); preview_layout.setSpacing(10)
        tools = QHBoxLayout()
        label = QLabel("游戏画面"); label.setObjectName("section"); tools.addWidget(label); tools.addStretch()
        self.viewport_button = self._button("① 框选游戏", self.select_viewport, tools, "quiet")
        self.layout_button = self._button("② 定位牌桌", self.auto_layout, tools, "quiet")
        self.analyze_button = self._button("③ 识别卡片", self.analyze_image, tools, "primary")
        preview_layout.addLayout(tools)
        self.view = BoardView(); self.view.set_mode("browse")
        self.view.rectangle_selected.connect(self.on_rectangle)
        self.view.point_selected.connect(self.on_point)
        self.view.slot_changed.connect(self.on_slot, Qt.ConnectionType.QueuedConnection)
        self.view.card_selected.connect(self.show_card)
        preview_layout.addWidget(self.view, 1)
        overlays = QHBoxLayout()
        self.grid_toggle = QCheckBox("牌桌格子"); self.grid_toggle.setChecked(True)
        self.grid_toggle.setToolTip("绿色实线：实际边缘；青色虚线：拟合；黄色实线：手动校准")
        self.cards_toggle = QCheckBox("卡片位置"); self.cards_toggle.setChecked(True)
        self.names_toggle = QCheckBox("卡片名称")
        for toggle in (self.grid_toggle, self.cards_toggle, self.names_toggle):
            overlays.addWidget(toggle); toggle.toggled.connect(self.update_overlays)
        overlays.addStretch(); self._button("适应画面", lambda: self.view.fit_image(), overlays, "quiet")
        preview_layout.addLayout(overlays)
        self.image_info = QLabel("尚无画面 · 支持滚轮缩放、拖动查看"); self.image_info.setObjectName("muted"); preview_layout.addWidget(self.image_info)
        horizontal.addWidget(preview)

        side = QGroupBox(); side.setMinimumWidth(340); side.setMaximumWidth(440)
        side_layout = QVBoxLayout(side); side_layout.setContentsMargins(14, 8, 14, 14)
        self.inspector = QTabWidget(); side_layout.addWidget(self.inspector)
        recognition = QWidget(); rec_layout = QVBoxLayout(recognition); rec_layout.setContentsMargins(0, 14, 0, 0); rec_layout.setSpacing(12)
        self.hud = QLabel("回合 —    阶段 —\n我方 LP —    对方 LP —"); self.hud.setWordWrap(True); self.hud.setObjectName("hud"); rec_layout.addWidget(self.hud)
        heading = QLabel("场上与手牌"); heading.setObjectName("section"); rec_layout.addWidget(heading)
        self.tabs = QTabWidget(); self.tables = []
        for name in ("我方", "对方", "共享 / 未知"):
            table = QTableWidget(0, 3); table.setHorizontalHeaderLabels(["位置", "卡片", "识别"])
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            table.verticalHeader().setVisible(False); table.verticalHeader().setDefaultSectionSize(40)
            table.setShowGrid(False); table.setAlternatingRowColors(True)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.cellClicked.connect(self.table_card_clicked)
            self.tabs.addTab(table, name); self.tables.append(table)
        self.tabs.setMinimumHeight(155); rec_layout.addWidget(self.tabs, 1)
        self.tabs.setToolTip("只列出检测到的卡片；空列表不能证明该区域为空")
        self.card_detail = QLabel("点击画面中的卡片或列表，查看卡名与候选结果。\n未能确认的卡片会保留为“未知”。")
        self.card_detail.setWordWrap(True); self.card_detail.setObjectName("muted"); rec_layout.addWidget(self.card_detail)
        self.card_preview = QLabel()
        self.card_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rec_layout.addWidget(self.card_preview)
        self.inspector.addTab(recognition, "识别结果")

        calibration = QWidget(); calibration.setObjectName("calibrationEditor")
        cal_layout = QVBoxLayout(calibration); cal_layout.setContentsMargins(0, 14, 4, 0); cal_layout.setSpacing(12)
        hint = QLabel("先在画面上框出游戏区域，再自动定位。\n有偏差时，在这里微调格子和点击位置。")
        hint.setWordWrap(True); hint.setObjectName("muted"); cal_layout.addWidget(hint)
        self.cal_status = QLabel(); self.cal_status.setWordWrap(True); self.cal_status.setObjectName("notice"); cal_layout.addWidget(self.cal_status)
        cal_layout.addWidget(QLabel("调整哪个位置")); self.target = QComboBox()
        for key in (*self.model.profile["points"], *self.model.profile["regions"]): self.target.addItem(REGIONS.get(key, key), key)
        cal_layout.addWidget(self.target)
        cal_layout.addWidget(QLabel("如何调整")); self.mode = QComboBox()
        for name, key in (("浏览画面（不修改）", "browse"), ("拖框调整区域", "region"), ("单击设置点击位置", "point"), ("拖动单个格子", "slots")):
            self.mode.addItem(name, key)
        cal_layout.addWidget(self.mode)
        self.phase_color = QComboBox(); self.phase_color.addItem("我方阶段颜色：蓝色", "blue"); self.phase_color.addItem("我方阶段颜色：红色", "red")
        self.phase_color.setCurrentIndex(0 if self.model.profile["selfPhaseColor"] == "blue" else 1); cal_layout.addWidget(self.phase_color)
        self.reviewed = QCheckBox("已核对双方格子与点击位置"); cal_layout.addWidget(self.reviewed)
        self.save_button = self._button("保存校准", self.save_calibration, cal_layout, "primary")
        self.load_button = self._button("载入已有校准", self.load_calibration, cal_layout, "quiet")
        cal_layout.addStretch()
        cal_scroll = QScrollArea(); cal_scroll.setWidgetResizable(True); cal_scroll.setWidget(calibration)
        cal_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector.addTab(cal_scroll, "牌桌校准")
        self.mode.currentIndexChanged.connect(self.edit_mode_changed)
        self.target.currentIndexChanged.connect(self.edit_mode_changed)
        self.phase_color.currentIndexChanged.connect(self.change_phase_color)
        self.reviewed.toggled.connect(self._refresh_buttons)

        strategy = QWidget(); strategy_layout = QVBoxLayout(strategy); strategy_layout.setContentsMargins(0, 14, 0, 0)
        title = QLabel(f"{DEFAULT_ROUTE['title']} · 固定路线"); title.setObjectName("section"); strategy_layout.addWidget(title)
        hint = QLabel("完成的步骤会显示 ✓。只有游戏画面确认动作生效后，才进入下一步。")
        hint.setWordWrap(True); hint.setObjectName("muted"); strategy_layout.addWidget(hint)
        self.steps = QListWidget()
        for index, (_, title) in enumerate(STEPS, 1):
            self.steps.addItem(f"{index:02d}  {title}"); self.steps.item(index - 1).setForeground(QColor("#94a7c1"))
        strategy_layout.addWidget(self.steps); self.route_layout.addWidget(strategy, 1)
        horizontal.addWidget(side); horizontal.setStretchFactor(0, 1); horizontal.setSizes([980, 380]); pages.addTab(horizontal, "识别与校准"); outer.addWidget(pages, 1)

        self.notice = QLabel("从“选择模拟器窗口”或“导入截图”开始。导入截图后，可以直接体验识别和校准。")
        self.notice.setWordWrap(True); self.notice.setObjectName("notice"); outer.addWidget(self.notice)
        actions = QHBoxLayout(); actions.setSpacing(10)
        self.observe_button = self._button("开始观察", lambda: self.start_session(False), actions, "primary")
        self.observe_button.setToolTip("持续识别画面，不操作游戏")
        self.execute_button = self._button("开始自动打牌", lambda: self.start_session(True), actions, "execute")
        self.execute_button.setToolTip("选择模拟器，并在“牌桌校准”中核对、保存后可用")
        self.pause_button = self._button("暂停", self.pause_session, actions)
        self.pause_button.setToolTip("执行动作中暂停会中止流程，需人工检查")
        self.stop_button = self._button("停止 · F8", self.stop_session, actions, "stop")
        actions.addStretch(); label = QLabel("观察只读画面 · 执行需要先完成校准"); label.setObjectName("muted"); actions.addWidget(label)
        self.log_toggle = self._button("操作记录 +", lambda: None, actions, "quiet"); self.log_toggle.setCheckable(True)
        outer.addLayout(actions)
        self.logs = QPlainTextEdit(); self.logs.setReadOnly(True); self.logs.setMaximumBlockCount(400); self.logs.setMaximumHeight(100); self.logs.hide()
        self.logs.setPlaceholderText("操作与识别记录会显示在这里")
        self.log_toggle.toggled.connect(self.logs.setVisible)
        self.log_toggle.toggled.connect(lambda shown: self.log_toggle.setText("收起记录 −" if shown else "操作记录 +"))
        outer.addWidget(self.logs)
        self.windows.currentIndexChanged.connect(self._refresh_buttons)
        self.inspector.currentChanged.connect(lambda index: self.mode.setCurrentIndex(0) if index != 1 else None)

    def refresh_run_history(self):
        self.last_image = None
        self.previous_run.setText("尚无运行记录")
        for path in sorted((DATA_DIR / "runs").glob("*/summary.json"), reverse=True):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                outcome = {"ended": "结束", "complete": "完成", "failed": "失败", "stopped": "中止"}[record["status"]]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            self.previous_run.setText(f"上次运行 · {outcome} · {record.get('reason') or record.get('window', '')}")
            for name in ("stopped.png", "complete.png", "latest.png"):
                if (path.parent / name).is_file():
                    self.last_image = path.parent / name
                    break
            break
        self.evidence_button.setVisible(self.last_image is not None)

    def open_run_image(self):
        if self.last_image:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_image)))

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
        backend = self.capture_backend.currentData()
        if backend == "wgc":
            self.status.setText("正在获取窗口画面 · WGC")
            self.notice.setText("请保持模拟器窗口未最小化。")
        else:
            self.status.setText("5 秒后获取画面")
            self.notice.setText("请在 5 秒内把目标模拟器切到前台。获取完成后可回到本控制台校准。")
        def capture():
            from .window import GameWindow
            window = GameWindow(target["title"], load_profile(), hwnd=target["hwnd"])
            return window.snapshot(backend)
        self._task("capture", capture)

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开游戏截图", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path: self.open_image_path(path)

    def open_image_path(self, path, preserve_profile=False):
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.model.set_source(image, preserve_profile)
        self.pages.setCurrentIndex(1)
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
        self.inspector.setCurrentIndex(1)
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
            self.pages.setCurrentIndex(1)
            self.model.set_source(value, preserve_profile=True)
            self.reviewed.setChecked(bool(self.model.profile.get("calibrated")))
            self.current_image = self.model.image; self.result = {}
            self.mode.setCurrentIndex(0)
            self.view.set_mode("browse"); self.view.set_frame(self.current_image, self.model.profile, {})
            self.status.setText("窗口画面已获取"); self.log("已获取模拟器画面，可开始框选与校准")
            self.notice.setText("已获取窗口画面，请框选游戏区域并核对格子与点击位置。")
        elif tag == "layout":
            self.inspector.setCurrentIndex(1)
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
            self.refresh_run_history()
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
        self.hud.setText(f"回合 {hud.get('turnNumber') or '—'}    ·    {phase}\n我方 LP {hud.get('selfLp') if hud.get('selfLp') is not None else '—'}    /    对方 LP {hud.get('opponentLp') if hud.get('opponentLp') is not None else '—'}")
        self.image_info.setText(f"{image.shape[1]} × {image.shape[0]}  ·  {'实时画面' if self.session else '离线截图'}  ·  格子虚线为推算，卡框不代表身份已确认")
        own = [c for c in result.get("cards", []) if c.get("controller") == "self"]
        matched = sum(c.get("cardId") is not None for c in own)
        self.home_state.setText(f"{self.hud.text()}\n我方检出 {len(own)} 张，已识别 {matched} 张")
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
        matches = card.get("candidates", [])
        names = "、".join(f"{match.get('name', '未知')}（{match.get('distance', '—')}）" for match in matches[:3])
        description = [card.get("name") or "身份未知", REGIONS.get(card.get("region"), "区域未知")]
        if names:
            description.append("候选及哈希距离：" + names)
        if card.get("cardId") is None:
            if len(matches) < 2:
                description.append("候选不足，无法比较")
            elif matches[0]["distance"] > self.model.profile["maxHashDistance"]:
                description.append("最近候选与截图差异过大")
            else:
                description.append("前两名候选过于接近")
        self.card_detail.setText("\n".join(description))
        self.card_preview.clear()
        if self.current_image is not None and card.get("box"):
            height, width = self.current_image.shape[:2]
            left, top, right, bottom = map(round, card["box"])
            patch = self.current_image[max(0, top):min(height, bottom), max(0, left):min(width, right)]
            if patch.size:
                rgb = cv2.cvtColor(patch, cv2.COLOR_BGR2RGB)
                image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888)
                self.card_preview.setPixmap(QPixmap.fromImage(image).scaledToHeight(96, Qt.TransformationMode.SmoothTransformation))

    def table_card_clicked(self, row, column):
        self.show_card(self.sender().item(row, column).data(Qt.ItemDataRole.UserRole))

    def start_session(self, execute):
        target = self.windows.currentData()
        if not target or self._threads: return
        if execute:
            issue = calibration_issue(self.model.profile)
            if issue or not self.reviewed.isChecked():
                self.notice.setText(issue or "请核对并保存当前校准配置")
                return
        self.mode.setCurrentIndex(0); self.view.set_mode("browse")
        self._failed_session = False
        self.completed_steps.clear()
        for index, (_, title) in enumerate(STEPS):
            self.steps.item(index).setText(f"{index + 1:02d}  {title}")
            self.steps.item(index).setForeground(QColor("#94a7c1"))
        try:
            output = new_run_directory(DATA_DIR / "runs")
        except OSError as error:
            self.session_failed(f"无法建立运行记录：{error}")
            return
        self.log(f"本次记录：{output}")
        backend = "mss" if execute else self.capture_backend.currentData()
        self.session = SessionThread(self.model.profile, target, output, execute, self, capture_backend=backend)
        self.session.frame.connect(self.on_frame); self.session.event.connect(self.on_event)
        self.session.failed.connect(self.session_failed); self.session.finished.connect(self.thread_finished)
        self._threads.add(self.session)
        self.status.setText("初始化引擎 · " + ("执行模式" if execute else "仅观察"))
        self.notice.setText("WGC 观察中可切回控制台，请保持模拟器窗口未最小化。F8 可停止。" if backend == "wgc" else
                            "初始化后请将模拟器切回前台。F8 可停止，窗口失焦时不会继续点击。")
        self.log("启动" + ("执行" if execute else "观察") + "：" + target["title"])
        self._refresh_buttons(); self.session.start()

    def pause_session(self):
        if not self.session: return
        if self.session.control.paused.is_set():
            self.session.control.resume(); self.pause_button.setText("暂停")
            self.notice.setText("继续前会重新读取窗口画面。" if self.session.capture_backend == "wgc" else
                                "继续前会重新读取画面，请切回模拟器。")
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
        elif key == "waiting-frame":
            self.status.setText("等待 WGC 新帧"); self.notice.setText(event["reason"])
        elif key == "frame-received":
            self.status.setText("仅观察中"); self.notice.setText(event["reason"])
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
        has_image = self.model.source is not None
        issue = calibration_issue(self.model.profile)
        verified = not issue
        conditions = []
        if not target:
            conditions.append("请选择游戏窗口")
        if issue:
            conditions.append(issue)
        elif not self.reviewed.isChecked():
            conditions.append("请核对当前校准")
        self.readiness.setText("开始前：" + " · ".join(conditions) if conditions else "窗口与校准已就绪，启动后检查起手和当前阶段")
        self.workflow_details[0].setText("已选择模拟器窗口" if target else "已导入截图 · 离线模式" if has_image else "选择模拟器窗口，或导入游戏截图")
        self.workflow_details[1].setText("校准已保存 · 可用于执行" if verified else "已有画面 · 请定位并核对牌桌" if has_image else "获取画面后，框选并定位牌桌")
        self.workflow_details[2].setText("运行中 · 可暂停或按 F8 停止" if active else "识别处理中，请稍候…" if busy else "选择窗口后可观察 · 校准后可执行")
        self.observe_button.setEnabled(idle and target)
        self.execute_button.setEnabled(idle and not conditions)
        self.pause_button.setEnabled(active and not self._closing); self.stop_button.setEnabled(active)
        for widget in (self.windows, self.capture_backend, self.refresh_button, self.open_button, self.load_button,
                       self.mode, self.target, self.phase_color, self.reviewed): widget.setEnabled(idle)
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

import copy

import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPixmap, QPen, QPolygonF, QPainter, QFont
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsPolygonItem

from .presentation import REGIONS


def pen(color, width=1.5, dashed=False):
    value = QPen(QColor(color), width)
    value.setCosmetic(True)
    if dashed: value.setStyle(Qt.PenStyle.DashLine)
    return value


class SlotItem(QGraphicsPolygonItem):
    def __init__(self, polygon, region, cell, view):
        super().__init__(polygon)
        self.region, self.cell, self.view = region, copy.deepcopy(cell), view
        source = cell["source"]
        color = "#f8c56b" if source == "manual" else "#42dc92" if source == "edges" else "#58c9f5"
        self.setPen(pen(color, dashed=source not in ("edges", "manual")))
        self.setBrush(QColor(0, 0, 0, 0))
        self.setToolTip(f"{REGIONS.get(region, region)} · 第 {cell['index']} 格\n" + ("手动校准" if source == "manual" else "实际边缘" if source == "edges" else "拟合推算，需核对"))
        self.setFlag(self.GraphicsItemFlag.ItemIsMovable, view.mode == "slots")
        self.setFlag(self.GraphicsItemFlag.ItemIsSelectable, view.mode == "slots")
        self.setZValue(2)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.view.mode == "slots" and not self.pos().isNull():
            points = self.mapToScene(self.polygon())
            w, h = self.view.image_size
            normalized = [[p.x() / w, p.y() / h] for p in points]
            self.view.slot_changed.emit({"region": self.region, "index": self.cell["index"], "polygon": normalized})


class BoardView(QGraphicsView):
    rectangle_selected = Signal(str, object)
    point_selected = Signal(str, object)
    slot_changed = Signal(object)
    card_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#10151f"))
        self.setMinimumSize(480, 180)
        self.setFrameShape(self.Shape.NoFrame)
        self.setDragMode(self.DragMode.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.mode, self.target = "browse", "extraDeck"
        self.image_size = (0, 0)
        self.image = None; self.profile = {}; self.result = {}
        self.fit_enabled = True; self.show_grid = True; self.show_cards = True; self.show_names = False
        self._start = None; self._rubber = None; self._cards = []

    def set_mode(self, mode, target=None):
        self.mode = mode
        if target is not None: self.target = target
        self.setDragMode(self.DragMode.ScrollHandDrag if mode == "browse" else self.DragMode.NoDrag)
        self.redraw()

    def set_frame(self, image, profile=None, result=None):
        changed_size = self.image_size != (image.shape[1], image.shape[0])
        self.image = image.copy(); self.image_size = (image.shape[1], image.shape[0])
        if profile is not None: self.profile = profile
        if result is not None: self.result = result
        self.redraw()
        if self.fit_enabled or changed_size: self.fit_image()

    def redraw(self):
        self.scene().clear(); self._rubber = None; self._cards = []
        if self.image is None:
            text = self.scene().addSimpleText("连接模拟器或导入一张截图\n\n在这里查看双方牌桌与手牌", QFont("Microsoft YaHei UI", 18))
            text.setBrush(QColor("#7890ae"))
            self.scene().setSceneRect(0, 0, 800, 450)
            bounds = text.boundingRect(); text.setPos((800 - bounds.width()) / 2, (450 - bounds.height()) / 2)
            return
        rgb = np.ascontiguousarray(self.image[:, :, ::-1])
        h, w = rgb.shape[:2]
        image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
        self.scene().addPixmap(QPixmap.fromImage(image)).setZValue(0)
        self.scene().setSceneRect(0, 0, w, h)
        if self.mode == "viewport":
            return
        if self.show_grid:
            for region, cells in self.profile.get("slots", {}).items():
                for cell in cells:
                    polygon = QPolygonF([QPointF(x * w, y * h) for x, y in cell["polygon"]])
                    self.scene().addItem(SlotItem(polygon, region, cell, self))
        if self.mode == "region" and self.target in self.profile.get("regions", {}):
            l, t, r, b = self.profile["regions"][self.target]
            self.scene().addRect(QRectF(l * w, t * h, (r - l) * w, (b - t) * h), pen("#ffbc65", dashed=True))
        if self.mode == "point" and self.target in self.profile.get("points", {}):
            x, y = self.profile["points"][self.target]; x *= w; y *= h
            self.scene().addEllipse(x - 7, y - 7, 14, 14, pen("#ffbc65", 2))
            self.scene().addLine(x - 12, y, x + 12, y, pen("#ffbc65"))
            self.scene().addLine(x, y - 12, x, y + 12, pen("#ffbc65"))
        if self.show_cards:
            for card in self.result.get("cards", []):
                l, t, r, b = card["box"]
                item = self.scene().addRect(QRectF(l, t, r - l, b - t), pen("#65a8ff" if card.get("cardId") is not None else "#ffb55c", 1.5))
                item.setZValue(3)
                item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                item.setToolTip(f"{card.get('name') or '身份未知'}\n{REGIONS.get(card.get('region'), '区域未知')}")
                self._cards.append((QRectF(l, t, r - l, b - t), card))
                if self.show_names:
                    text = self.scene().addSimpleText(card.get("name") or "待确认")
                    text.setBrush(QColor("#ffffff")); text.setPos(l, max(0, t - 22)); text.setZValue(4)

    def fit_image(self):
        if not self.sceneRect().isEmpty():
            self.fit_enabled = True
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit_enabled: self.fit_image()

    def wheelEvent(self, event):
        self.fit_enabled = False
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if 0.05 < self.transform().m11() * factor < 15:
            self.scale(factor, factor)
        event.accept()

    def _point(self, event):
        point = self.mapToScene(event.position().toPoint())
        w, h = self.image_size
        return QPointF(max(0, min(w, point.x())), max(0, min(h, point.y())))

    def mousePressEvent(self, event):
        if self.image is None or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        point = self._point(event)
        if self.mode == "point":
            w, h = self.image_size
            self.point_selected.emit(self.target, [point.x() / w, point.y() / h]); event.accept(); return
        if self.mode in ("viewport", "region"):
            self._start = point
            self._rubber = self.scene().addRect(QRectF(point, point), pen("#ffffff", 2, True))
            self._rubber.setZValue(10); event.accept(); return
        if self.mode == "browse":
            for rect, card in reversed(self._cards):
                if rect.contains(point):
                    self.card_selected.emit(card)
                    break
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._start is not None and self._rubber is not None:
            self._rubber.setRect(QRectF(self._start, self._point(event)).normalized()); event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._start is not None:
            rect = QRectF(self._start, self._point(event)).normalized()
            self._start = None
            if self._rubber is not None:
                self.scene().removeItem(self._rubber); self._rubber = None
            if rect.width() >= 10 and rect.height() >= 10:
                w, h = self.image_size
                self.rectangle_selected.emit(self.mode, [rect.left() / w, rect.top() / h, rect.right() / w, rect.bottom() / h])
            event.accept(); return
        super().mouseReleaseEvent(event)

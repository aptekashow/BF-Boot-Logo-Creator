from __future__ import annotations

import base64
import json
import sys
import uuid
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QRectF, QByteArray, QBuffer, QIODevice, Signal
from PySide6.QtGui import (
    QAction, QColor, QBrush, QPen, QPixmap, QImage, QPainter, QFont,
    QUndoCommand, QUndoStack
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QGraphicsView, QGraphicsScene,
    QGraphicsPixmapItem, QGraphicsTextItem, QGraphicsRectItem,
    QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsItem,
    QFileDialog, QMessageBox, QDockWidget, QListWidget, QListWidgetItem,
    QToolBar, QInputDialog, QColorDialog, QSpinBox, QDoubleSpinBox, QLabel,
    QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QFormLayout, QDialog,
    QDialogButtonBox, QCheckBox, QFontDialog, QSlider, QGroupBox
)

W, H = 288, 72
GREEN = QColor(0, 255, 0)
BLACK = QColor(0, 0, 0)
WHITE = QColor(255, 255, 255)
PROJECT_VERSION = 2
ALLOWED = {(0, 0, 0), (255, 255, 255), (0, 255, 0)}


def color_hex(color: QColor) -> str:
    return color.name(QColor.NameFormat.HexArgb)


def pen_data(pen: QPen) -> dict:
    return {"color": color_hex(pen.color()), "width": pen.widthF(),
            "style": pen.style().value, "cap": pen.capStyle().value,
            "join": pen.joinStyle().value}


def make_pen(data: dict) -> QPen:
    p = QPen(QColor(data.get("color", "#ffffffff")), float(data.get("width", 1)))
    p.setStyle(Qt.PenStyle(data.get("style", Qt.PenStyle.SolidLine.value)))
    p.setCapStyle(Qt.PenCapStyle(data.get("cap", Qt.PenCapStyle.SquareCap.value)))
    p.setJoinStyle(Qt.PenJoinStyle(data.get("join", Qt.PenJoinStyle.BevelJoin.value)))
    return p


def brush_data(brush: QBrush) -> dict:
    return {"color": color_hex(brush.color()), "style": brush.style().value}


def make_brush(data: dict) -> QBrush:
    return QBrush(QColor(data.get("color", "#00000000")),
                  Qt.BrushStyle(data.get("style", Qt.BrushStyle.SolidPattern.value)))


class LogoScene(QGraphicsScene):
    def __init__(self):
        super().__init__(0, 0, W, H)
        self.setBackgroundBrush(QBrush(GREEN))
        self.setSceneRect(0, 0, W, H)


class LogoView(QGraphicsView):
    interaction_started = Signal()
    interaction_finished = Signal()

    def drawForeground(self, painter, rect):
        # Editor-only frame; excluded from the exported image.
        painter.save()
        pen = QPen(QColor(245, 245, 245, 220), 0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0, 0, W, H))
        painter.restore()

    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor(34, 37, 43))
        self.setMinimumSize(650, 260)
        self.scale(3.0, 3.0)
        self._dragging = False

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.interaction_started.emit()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._dragging:
            self._dragging = False
            self.interaction_finished.emit()


class SnapshotCommand(QUndoCommand):
    def __init__(self, window, before, after, label):
        super().__init__(label)
        self.window, self.before, self.after = window, before, after

    def undo(self):
        self.window.restore_snapshot(self.before)

    def redo(self):
        self.window.restore_snapshot(self.after)


class ExportDialog(QDialog):
    def __init__(self, parent, source: QImage):
        super().__init__(parent)
        self.setWindowTitle("Настройки экспорта Betaflight")
        self.source = source
        self.mode = QComboBox()
        self.mode.addItem("Ближайший из 3 цветов", "nearest")
        self.mode.addItem("Чёрно-белый порог", "threshold")
        self.mode.addItem("Дизеринг Флойда — Стейнберга", "dither")
        self.threshold = QSlider(Qt.Orientation.Horizontal)
        self.threshold.setRange(0, 255)
        self.threshold.setValue(128)
        self.threshold_label = QLabel("Порог: 128")
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(864, 216)
        self.preview.setStyleSheet("background:#30343b;")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow("Преобразование цветов:", self.mode)
        form.addRow(self.threshold_label, self.threshold)
        layout.addLayout(form)
        layout.addWidget(self.preview)
        layout.addWidget(QLabel("Зелёный (RGB 0,255,0) — прозрачный цвет."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.update_preview)
        self.threshold.valueChanged.connect(self.update_preview)
        self.update_preview()

    def converted(self) -> Image.Image:
        src = self.source.convertToFormat(QImage.Format.Format_RGB32)
        rgb = Image.new("RGB", (W, H))
        rgb.putdata([(src.pixelColor(x, y).red(), src.pixelColor(x, y).green(),
                      src.pixelColor(x, y).blue()) for y in range(H) for x in range(W)])
        mode = self.mode.currentData()
        if mode == "dither":
            # Error diffusion against the fixed Betaflight palette (never invent colors).
            pixels = [list(pixel) for pixel in rgb.getdata()]
            palette = ((0, 0, 0), (255, 255, 255), (0, 255, 0))
            result = []
            for y in range(H):
                for x in range(W):
                    i = y * W + x
                    old_pixel = pixels[i]
                    chosen = min(palette, key=lambda c: sum((old_pixel[k] - c[k]) ** 2 for k in range(3)))
                    result.append(chosen)
                    error = [old_pixel[k] - chosen[k] for k in range(3)]
                    for dx, dy, weight in ((1, 0, 7/16), (-1, 1, 3/16), (0, 1, 5/16), (1, 1, 1/16)):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < W and ny < H:
                            j = ny * W + nx
                            for k in range(3):
                                pixels[j][k] = max(0, min(255, pixels[j][k] + error[k] * weight))
            result_image = Image.new("RGB", (W, H))
            result_image.putdata(result)
            return result_image
        if mode == "threshold":
            out = []
            t = self.threshold.value()
            for r, g, b in rgb.getdata():
                if g > max(r, b) and g >= t:
                    out.append((0, 255, 0))
                else:
                    lum = (r * 299 + g * 587 + b * 114) // 1000
                    out.append((255, 255, 255) if lum >= t else (0, 0, 0))
            result = Image.new("RGB", (W, H)); result.putdata(out)
            return result
        out = []
        palette = ((0, 0, 0), (255, 255, 255), (0, 255, 0))
        for r, g, b in rgb.getdata():
            out.append(min(palette, key=lambda c: (r-c[0])**2+(g-c[1])**2+(b-c[2])**2))
        result = Image.new("RGB", (W, H)); result.putdata(out)
        return result

    def update_preview(self, *_):
        self.threshold_label.setText(f"Порог: {self.threshold.value()}")
        preview = self.converted().resize((864, 216), Image.Resampling.NEAREST)
        raw = preview.tobytes("raw", "RGB")
        image = QImage(raw, 864, 216, 864 * 3, QImage.Format.Format_RGB888).copy()
        from PySide6.QtGui import QPixmap
        self.preview.setPixmap(QPixmap.fromImage(image))


class LogoEditor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Создатель загрузочного логотипа BF")
        self.resize(1420, 850)
        self.scene = LogoScene()
        self.view = LogoView(self.scene)
        self.undo_stack = QUndoStack(self)
        self._restoring = False
        self._interaction_before = None
        self._property_before = None
        self._build_ui()
        self._build_actions()
        self.view.interaction_started.connect(self.begin_interaction)
        self.view.interaction_finished.connect(self.end_interaction)
        self.scene.selectionChanged.connect(self.selection_changed)
        self._add_starter_hint()
        self.undo_stack.setUndoLimit(150)

    def _build_ui(self):
        self.setCentralWidget(self.view)
        self._build_layers_dock()
        self._build_properties_dock()
        toolbar = QToolBar("Объекты", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        tools = [
            ("Текст", self.add_text), ("Импорт изображения", self.add_image),
            ("Прямоугольник", self.add_rectangle), ("Эллипс", self.add_ellipse),
            ("Линия", self.add_line), ("Дублировать", self.duplicate),
            ("Удалить", self.delete_layer), ("По размеру", self.fit_canvas),
            ("Экспорт BMP", self.export_bmp),
        ]
        for label, callback in tools:
            action = QAction(label, self)
            action.triggered.connect(callback)
            toolbar.addAction(action)
        self.statusBar().showMessage("288 × 72 пикс. · зелёный прозрачный · перетаскивание — перемещение · колесо — масштаб")

    def _build_layers_dock(self):
        dock = QDockWidget("Слои", self)
        panel = QWidget(); layout = QVBoxLayout(panel)
        self.layers = QListWidget()
        self.layers.currentRowChanged.connect(self.select_layer)
        self.layers.itemChanged.connect(self.layer_item_changed)
        layout.addWidget(self.layers)
        row = QHBoxLayout()
        for label, callback in [("↑", self.layer_up), ("↓", self.layer_down),
                                ("Переименовать", self.rename_layer), ("Удалить", self.delete_layer)]:
            button = QPushButton(label); button.clicked.connect(callback); row.addWidget(button)
        layout.addLayout(row)
        self.lock_button = QPushButton("Заблокировать / разблокировать")
        self.lock_button.clicked.connect(self.toggle_lock)
        layout.addWidget(self.lock_button)
        dock.setWidget(panel); dock.setMinimumWidth(220)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

    def _build_properties_dock(self):
        dock = QDockWidget("Свойства объекта", self)
        panel = QWidget(); root = QVBoxLayout(panel)
        form = QFormLayout()
        self.x_spin = self._spin(-10000, 10000, 1)
        self.y_spin = self._spin(-10000, 10000, 1)
        self.scale_spin = self._double_spin(0.05, 20, 0.05, 2)
        self.rotation_spin = self._double_spin(-3600, 3600, 1, 1)
        self.opacity_spin = self._double_spin(0, 1, 0.05, 2)
        self.width_spin = self._double_spin(0.1, 2000, 1, 1)
        self.height_spin = self._double_spin(0.1, 2000, 1, 1)
        for label, widget in [("X", self.x_spin), ("Y", self.y_spin),
                              ("Масштаб", self.scale_spin), ("Поворот °", self.rotation_spin),
                              ("Непрозрачность", self.opacity_spin), ("Ширина", self.width_spin),
                              ("Высота", self.height_spin)]:
            form.addRow(label, widget)
        root.addLayout(form)
        self.fill_button = QPushButton("Цвет заливки")
        self.stroke_button = QPushButton("Цвет контура")
        self.text_color_button = QPushButton("Цвет текста")
        self.font_button = QPushButton("Шрифт…")
        self.edit_text_button = QPushButton("Изменить текст…")
        for b, fn in [(self.fill_button, self.choose_fill), (self.stroke_button, self.choose_stroke),
                      (self.text_color_button, self.choose_text_color), (self.font_button, self.choose_font),
                      (self.edit_text_button, self.edit_text)]:
            b.clicked.connect(fn); root.addWidget(b)
        self.stroke_width = self._double_spin(0, 50, 0.5, 1)
        sf = QFormLayout(); sf.addRow("Толщина контура", self.stroke_width); root.addLayout(sf)
        self.apply_button = QPushButton("Применить свойства")
        self.apply_button.clicked.connect(self.apply_properties)
        root.addWidget(self.apply_button)
        root.addStretch(1)
        dock.setWidget(panel); dock.setMinimumWidth(240)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self._property_widgets = [self.x_spin, self.y_spin, self.scale_spin, self.rotation_spin,
                                  self.opacity_spin, self.width_spin, self.height_spin,
                                  self.stroke_width]
        for widget in self._property_widgets:
            widget.editingFinished.connect(self.apply_properties)
        self._set_properties_enabled(False)

    @staticmethod
    def _spin(minimum, maximum, step):
        w = QSpinBox(); w.setRange(minimum, maximum); w.setSingleStep(step); return w

    @staticmethod
    def _double_spin(minimum, maximum, step, decimals):
        w = QDoubleSpinBox(); w.setRange(minimum, maximum); w.setSingleStep(step)
        w.setDecimals(decimals); return w

    def _build_actions(self):
        file_menu = self.menuBar().addMenu("Файл")
        for label, callback, shortcut in [
            ("Создать", self.new_document, "Ctrl+N"), ("Открыть проект…", self.open_project, "Ctrl+O"),
            ("Сохранить проект…", self.save_project, "Ctrl+S"), ("Экспорт BMP…", self.export_bmp, "Ctrl+E")]:
            action = QAction(label, self); action.setShortcut(shortcut)
            action.triggered.connect(callback); file_menu.addAction(action)
        edit_menu = self.menuBar().addMenu("Правка")
        for label, callback, shortcut in [
            ("Отменить", self.undo_stack.undo, "Ctrl+Z"), ("Повторить", self.undo_stack.redo, "Ctrl+Shift+Z")]:
            action = QAction(label, self); action.setShortcut(shortcut)
            action.triggered.connect(callback); edit_menu.addAction(action)

    def _add_starter_hint(self):
        item = self.scene.addText("ВАШ ЛОГОТИП")
        item.setDefaultTextColor(WHITE); item.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        item.setPos(88, 24); self._make_editable(item, "Text")
        item.setSelected(True)
        self.refresh_layers()

    def _make_editable(self, item, name):
        item.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsFocusable)
        item.setData(0, name); item.setData(1, False)
        if not item.data(2):
            item.setData(2, str(uuid.uuid4()))
        item.setZValue(self._next_z())
        return item

    def _next_z(self):
        return max((i.zValue() for i in self.scene.items()), default=0) + 1

    def _selected(self):
        items = self.scene.selectedItems()
        return items[0] if items else None

    def begin_interaction(self):
        if not self._restoring:
            self._interaction_before = self.snapshot()

    def end_interaction(self):
        if self._interaction_before is not None:
            before, self._interaction_before = self._interaction_before, None
            self._push_snapshot(before, "Переместить объект")

    def _push_snapshot(self, before, label):
        if self._restoring:
            return
        after = self.snapshot()
        if before != after:
            self.undo_stack.push(SnapshotCommand(self, before, after, label))

    def snapshot(self):
        data = []
        for item in sorted(self.scene.items(), key=lambda obj: obj.zValue()):
            common = {"x": item.x(), "y": item.y(), "z": item.zValue(),
                      "rotation": item.rotation(), "sx": item.scale(),
                      "opacity": item.opacity(), "visible": item.isVisible(),
                      "name": str(item.data(0) or "Слой"), "locked": bool(item.data(1)),
                      "id": str(item.data(2) or "")}
            if isinstance(item, QGraphicsTextItem):
                common.update(type="text", text=item.toPlainText(),
                              color=color_hex(item.defaultTextColor()), font=item.font().toString())
            elif isinstance(item, QGraphicsPixmapItem):
                ba = QByteArray(); buffer = QBuffer(ba); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                item.pixmap().save(buffer, "PNG")
                common.update(type="image", png=base64.b64encode(bytes(ba)).decode("ascii"))
            elif isinstance(item, QGraphicsRectItem):
                r = item.rect()
                common.update(type="rect", w=r.width(), h=r.height(),
                              pen=pen_data(item.pen()), brush=brush_data(item.brush()))
            elif isinstance(item, QGraphicsEllipseItem):
                r = item.rect()
                common.update(type="ellipse", w=r.width(), h=r.height(),
                              pen=pen_data(item.pen()), brush=brush_data(item.brush()))
            elif isinstance(item, QGraphicsLineItem):
                line = item.line()
                common.update(type="line", x1=line.x1(), y1=line.y1(),
                              x2=line.x2(), y2=line.y2(), pen=pen_data(item.pen()))
            else:
                continue
            data.append(common)
        return data

    def restore_snapshot(self, data):
        selected_ids = {str(item.data(2)) for item in self.scene.selectedItems()
                        if item.data(2)}
        self._restoring = True
        self.scene.clear()
        for d in data:
            kind = d["type"]
            if kind == "text":
                item = self.scene.addText(d["text"])
                item.setDefaultTextColor(QColor(d["color"]))
                font = QFont()
                if not font.fromString(d["font"]):
                    font = QFont("Arial", 12)
                item.setFont(font)
            elif kind == "image":
                pix = QPixmap(); pix.loadFromData(base64.b64decode(d["png"]), "PNG")
                item = self.scene.addPixmap(pix)
            elif kind in ("rect", "ellipse"):
                rect = QRectF(0, 0, float(d["w"]), float(d["h"]))
                item = (self.scene.addRect(rect) if kind == "rect"
                        else self.scene.addEllipse(rect))
                item.setPen(make_pen(d["pen"])); item.setBrush(make_brush(d["brush"]))
            elif kind == "line":
                item = self.scene.addLine(d["x1"], d["y1"], d["x2"], d["y2"])
                item.setPen(make_pen(d["pen"]))
            else:
                continue
            item.setPos(float(d["x"]), float(d["y"]))
            item.setRotation(float(d.get("rotation", 0)))
            item.setScale(float(d.get("sx", 1)))
            item.setOpacity(float(d.get("opacity", 1)))
            item.setZValue(float(d["z"]))
            item.setVisible(bool(d.get("visible", True)))
            self._make_editable(item, d.get("name", kind.title()))
            item.setZValue(float(d["z"]))
            item.setData(1, bool(d.get("locked", False)))
            item.setData(2, d.get("id") or str(uuid.uuid4()))
            if str(item.data(2)) in selected_ids:
                item.setSelected(True)
            if d.get("locked"):
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self._restoring = False
        self.refresh_layers()
        self.selection_changed()

    def _add(self, item, name, label):
        # Shape/image constructors add directly to the scene; temporarily detach
        # the new item so the undo baseline represents the actual previous state.
        self.scene.removeItem(item)
        before = self.snapshot()
        self.scene.addItem(item)
        self._make_editable(item, name)
        item.setSelected(True)
        self.refresh_layers()
        self._push_snapshot(before, label)

    def add_text(self):
        value, ok = QInputDialog.getText(self, "Добавить текст", "Текст:")
        if not ok or not value: return
        item = self.scene.addText(value)
        item.setDefaultTextColor(WHITE); item.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        item.setPos(10, 10); self._add(item, "Text", "Добавить текст")

    def add_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт изображения", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif)")
        if not path: return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Ошибка импорта", "Формат изображения не поддерживается или файл повреждён."); return
        item = self.scene.addPixmap(pix)
        if pix.width() > W or pix.height() > H:
            item.setScale(min(W / pix.width(), H / pix.height()))
        item.setPos(0, 0); self._add(item, Path(path).name, "Импорт изображения")

    def add_rectangle(self):
        item = self.scene.addRect(QRectF(0, 0, 80, 36), QPen(WHITE, 1), QBrush(Qt.BrushStyle.NoBrush))
        item.setPos(10, 10); self._add(item, "Rectangle", "Добавить прямоугольник")

    def add_ellipse(self):
        item = self.scene.addEllipse(QRectF(0, 0, 48, 32), QPen(WHITE, 1), QBrush(Qt.BrushStyle.NoBrush))
        item.setPos(10, 10); self._add(item, "Ellipse", "Добавить эллипс")

    def add_line(self):
        item = self.scene.addLine(0, 0, 80, 0, QPen(WHITE, 1))
        item.setPos(10, 10); self._add(item, "Line", "Добавить линию")

    def duplicate(self):
        source = self._selected()
        if source is None: return
        before = self.snapshot()
        clone_data = next((d for d in self.snapshot() if d["name"] == source.data(0)
                           and abs(d["x"]-source.x()) < .001 and abs(d["y"]-source.y()) < .001), None)
        if clone_data is None: return
        clone_data = dict(clone_data); clone_data["x"] += 5; clone_data["y"] += 5
        clone_data["name"] = str(clone_data["name"]) + " copy"
        self.restore_snapshot(before + [clone_data])
        self._push_snapshot(before, "Дублировать объект")

    def refresh_layers(self):
        self.layers.blockSignals(True); self.layers.clear()
        for item in sorted(self.scene.items(), key=lambda obj: obj.zValue(), reverse=True):
            name = str(item.data(0) or "Layer")
            translated = {"Text": "Текст", "Rectangle": "Прямоугольник", "Ellipse": "Эллипс", "Line": "Линия", "Layer": "Слой"}
            entry = QListWidgetItem(("🔒 " if item.data(1) else "") + translated.get(name, name))
            entry.setData(Qt.ItemDataRole.UserRole, item)
            entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            entry.setCheckState(Qt.CheckState.Checked if item.isVisible() else Qt.CheckState.Unchecked)
            self.layers.addItem(entry)
            if item.isSelected(): self.layers.setCurrentItem(entry)
        self.layers.blockSignals(False)

    def layer_item_changed(self, entry):
        item = entry.data(Qt.ItemDataRole.UserRole)
        if item is None: return
        before = self.snapshot()
        item.setVisible(entry.checkState() == Qt.CheckState.Checked)
        self._push_snapshot(before, "Изменить видимость слоя")

    def select_layer(self, row):
        self.scene.clearSelection()
        if row >= 0:
            item = self.layers.item(row).data(Qt.ItemDataRole.UserRole)
            if item is not None: item.setSelected(True)
        self.selection_changed()

    def selection_changed(self):
        item = self._selected()
        self._set_properties_enabled(item is not None)
        if item is None: return
        is_text = isinstance(item, QGraphicsTextItem)
        is_shape = isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem))
        is_line = isinstance(item, QGraphicsLineItem)
        self.fill_button.setEnabled(is_shape)
        self.stroke_button.setEnabled(is_shape or is_line)
        self.text_color_button.setEnabled(is_text)
        self.font_button.setEnabled(is_text)
        self.edit_text_button.setEnabled(is_text)
        self.width_spin.setEnabled(is_shape)
        self.height_spin.setEnabled(is_shape)
        self.stroke_width.setEnabled(is_shape or is_line)
        widgets = self._property_widgets
        for w in widgets: w.blockSignals(True)
        self.x_spin.setValue(round(item.x())); self.y_spin.setValue(round(item.y()))
        self.scale_spin.setValue(item.scale()); self.rotation_spin.setValue(item.rotation())
        self.opacity_spin.setValue(item.opacity())
        rect = item.boundingRect()
        self.width_spin.setValue(max(.1, rect.width() * item.scale()))
        self.height_spin.setValue(max(.1, rect.height() * item.scale()))
        if isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem)):
            self.stroke_width.setValue(item.pen().widthF())
        elif isinstance(item, QGraphicsLineItem):
            self.stroke_width.setValue(item.pen().widthF())
        else: self.stroke_width.setValue(1)
        for w in widgets: w.blockSignals(False)

    def _set_properties_enabled(self, enabled):
        for w in self._property_widgets: w.setEnabled(enabled)
        for w in [self.fill_button, self.stroke_button, self.text_color_button,
                  self.font_button, self.edit_text_button, self.apply_button]: w.setEnabled(enabled)

    def _apply_transform(self, item):
        item.setPos(self.x_spin.value(), self.y_spin.value())
        item.setScale(self.scale_spin.value()); item.setRotation(self.rotation_spin.value())
        item.setOpacity(self.opacity_spin.value())
        if isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem)):
            r = item.rect()
            item.setRect(r.x(), r.y(), self.width_spin.value()/max(item.scale(), .001),
                         self.height_spin.value()/max(item.scale(), .001))
            p = item.pen(); p.setWidthF(self.stroke_width.value()); item.setPen(p)

    def apply_properties(self):
        item = self._selected()
        if item is None or self._restoring: return
        before = self.snapshot()
        self._apply_transform(item)
        self._push_snapshot(before, "Изменить свойства")
        self.selection_changed()

    def _color_action(self, title, initial, setter):
        color = QColorDialog.getColor(initial, self, title, QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if not color.isValid(): return
        item = self._selected()
        if item is None: return
        before = self.snapshot(); setter(item, color)
        self._push_snapshot(before, title)

    def choose_fill(self):
        item = self._selected()
        if isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem)):
            self._color_action("Цвет заливки", item.brush().color(),
                               lambda obj, c: obj.setBrush(QBrush(c)))

    def choose_stroke(self):
        item = self._selected()
        if isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem, QGraphicsLineItem)):
            def set_color(obj, c):
                p = obj.pen(); p.setColor(c); obj.setPen(p)
            self._color_action("Цвет контура", item.pen().color(), set_color)

    def choose_text_color(self):
        item = self._selected()
        if isinstance(item, QGraphicsTextItem):
            self._color_action("Цвет текста", item.defaultTextColor(),
                               lambda obj, c: obj.setDefaultTextColor(c))

    def choose_font(self):
        item = self._selected()
        if not isinstance(item, QGraphicsTextItem): return
        font, ok = QFontDialog.getFont(item.font(), self, "Text font")
        if ok:
            before = self.snapshot(); item.setFont(font)
            self._push_snapshot(before, "Изменить шрифт")

    def edit_text(self):
        item = self._selected()
        if not isinstance(item, QGraphicsTextItem): return
        value, ok = QInputDialog.getMultiLineText(self, "Изменить текст", "Текст:", item.toPlainText())
        if ok:
            before = self.snapshot()
            item.setPlainText(value)
            self._push_snapshot(before, "Изменить текст")
            self.selection_changed()

    def _change_z(self, delta):
        item = self._selected()
        if item is None: return
        before = self.snapshot()
        ordered = sorted(self.scene.items(), key=lambda obj: obj.zValue())
        index = ordered.index(item); target = max(0, min(len(ordered)-1, index + delta))
        ordered.pop(index); ordered.insert(target, item)
        for z, obj in enumerate(ordered): obj.setZValue(z)
        self.refresh_layers(); self._push_snapshot(before, "Изменить порядок слоёв")

    def layer_up(self): self._change_z(1)
    def layer_down(self): self._change_z(-1)

    def rename_layer(self):
        item = self._selected()
        if item is None: return
        name, ok = QInputDialog.getText(self, "Переименовать слой", "Название:", text=str(item.data(0)))
        if ok and name.strip():
            before = self.snapshot(); item.setData(0, name.strip())
            self.refresh_layers(); self._push_snapshot(before, "Переименовать слой")

    def toggle_lock(self):
        item = self._selected()
        if item is None: return
        before = self.snapshot(); locked = not bool(item.data(1))
        item.setData(1, locked)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, not locked)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.refresh_layers(); self._push_snapshot(before, "Заблокировать слой" if locked else "Разблокировать слой")

    def delete_layer(self):
        item = self._selected()
        if item is None: return
        before = self.snapshot(); self.scene.removeItem(item)
        self.refresh_layers(); self._push_snapshot(before, "Удалить слой")

    def fit_canvas(self):
        self.view.resetTransform()
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def export_image(self):
        image = QImage(W, H, QImage.Format.Format_RGB32); image.fill(GREEN)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, False)
        self.scene.render(painter, QRectF(0, 0, W, H), QRectF(0, 0, W, H))
        painter.end()
        return image

    def export_bmp(self):
        dialog = ExportDialog(self, self.export_image())
        if dialog.exec() != QDialog.DialogCode.Accepted: return
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить BMP для Betaflight", "bootlogo.bmp", "Растровое изображение (*.bmp)")
        if not path: return
        if not path.lower().endswith(".bmp"): path += ".bmp"
        image = dialog.converted()
        image.save(path, format="BMP")
        check = Image.open(path).convert("RGB")
        colors = set(check.getdata())
        if check.size != (W, H) or not colors.issubset(ALLOWED):
            QMessageBox.critical(self, "Ошибка экспорта", "Проверка BMP не пройдена."); return
        QMessageBox.information(self, "Экспорт завершён",
            f"Saved and validated:\n{path}\n288 × 72 px · {len(colors)} colors\nGreen is transparent.")

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить проект", "logo.bflogo.json",
                                               "Проект BF Logo (*.bflogo.json)")
        if not path: return
        if not path.lower().endswith(".bflogo.json"): path += ".bflogo.json"
        payload = {"format": "bf-boot-logo-project", "version": PROJECT_VERSION,
                   "canvas": [W, H], "layers": self.snapshot()}
        try: Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc: QMessageBox.critical(self, "Ошибка сохранения", str(exc))

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть проект", "", "Проект BF Logo (*.bflogo.json *.json)")
        if not path: return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if payload.get("format") != "bf-boot-logo-project" or payload.get("canvas") != [W, H]:
                raise ValueError("Неподдерживаемый формат проекта или размер холста.")
            if not isinstance(payload.get("layers"), list): raise ValueError("Некорректный список слоёв.")
            for layer in payload["layers"]:
                if layer.get("type") not in {"text", "image", "rect", "ellipse", "line"}:
                    raise ValueError("Проект содержит неподдерживаемый слой.")
            self.restore_snapshot(payload["layers"]); self.undo_stack.clear()
        except Exception as exc: QMessageBox.critical(self, "Ошибка открытия", str(exc))

    def new_document(self):
        if QMessageBox.question(self, "Новый проект", "Очистить текущий холст?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        before = self.snapshot(); self.scene.clear(); self._push_snapshot(before, "New document")
        self.refresh_layers()

    def closeEvent(self, event):
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Создатель загрузочного логотипа BF")
    window = LogoEditor(); window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

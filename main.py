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
        self.setWindowTitle("Betaflight export settings")
        self.source = source
        self.mode = QComboBox()
        self.mode.addItem("Nearest of 3 colors", "nearest")
        self.mode.addItem("Black / white threshold", "threshold")
        self.mode.addItem("Floyd–Steinberg dithering", "dither")
        self.threshold = QSlider(Qt.Orientation.Horizontal)
        self.threshold.setRange(0, 255)
        self.threshold.setValue(128)
        self.threshold_label = QLabel("Threshold: 128")
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(864, 216)
        self.preview.setStyleSheet("background:#30343b;")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow("Color conversion:", self.mode)
        form.addRow(self.threshold_label, self.threshold)
        layout.addLayout(form)
        layout.addWidget(self.preview)
        layout.addWidget(QLabel("Green (RGB 0,255,0) is the transparency key."))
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
        self.threshold_label.setText(f"Threshold: {self.threshold.value()}")
        preview = self.converted().resize((864, 216), Image.Resampling.NEAREST)
        raw = preview.tobytes("raw", "RGB")
        image = QImage(raw, 864, 216, 864 * 3, QImage.Format.Format_RGB888).copy()
        from PySide6.QtGui import QPixmap
        self.preview.setPixmap(QPixmap.fromImage(image))


class LogoEditor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BF Boot Logo Creator")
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
        toolbar = QToolBar("Objects", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        tools = [
            ("Text", self.add_text), ("Import image", self.add_image),
            ("Rectangle", self.add_rectangle), ("Ellipse", self.add_ellipse),
            ("Line", self.add_line), ("Duplicate", self.duplicate),
            ("Delete", self.delete_layer), ("Fit canvas", self.fit_canvas),
            ("Export BMP", self.export_bmp),
        ]
        for label, callback in tools:
            action = QAction(label, self)
            action.triggered.connect(callback)
            toolbar.addAction(action)
        self.statusBar().showMessage("288 × 72 px · green is transparent · drag to move · wheel to zoom")

    def _build_layers_dock(self):
        dock = QDockWidget("Layers", self)
        panel = QWidget(); layout = QVBoxLayout(panel)
        self.layers = QListWidget()
        self.layers.currentRowChanged.connect(self.select_layer)
        self.layers.itemChanged.connect(self.layer_item_changed)
        layout.addWidget(self.layers)
        row = QHBoxLayout()
        for label, callback in [("↑", self.layer_up), ("↓", self.layer_down),
                                ("Rename", self.rename_layer), ("Delete", self.delete_layer)]:
            button = QPushButton(label); button.clicked.connect(callback); row.addWidget(button)
        layout.addLayout(row)
        self.lock_button = QPushButton("Lock / unlock")
        self.lock_button.clicked.connect(self.toggle_lock)
        layout.addWidget(self.lock_button)
        dock.setWidget(panel); dock.setMinimumWidth(220)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

    def _build_properties_dock(self):
        dock = QDockWidget("Object properties", self)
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
                              ("Scale", self.scale_spin), ("Rotation °", self.rotation_spin),
                              ("Opacity", self.opacity_spin), ("Width", self.width_spin),
                              ("Height", self.height_spin)]:
            form.addRow(label, widget)
        root.addLayout(form)
        self.fill_button = QPushButton("Fill color")
        self.stroke_button = QPushButton("Stroke color")
        self.text_color_button = QPushButton("Text color")
        self.font_button = QPushButton("Font…")
        self.edit_text_button = QPushButton("Edit text…")
        for b, fn in [(self.fill_button, self.choose_fill), (self.stroke_button, self.choose_stroke),
                      (self.text_color_button, self.choose_text_color), (self.font_button, self.choose_font),
                      (self.edit_text_button, self.edit_text)]:
            b.clicked.connect(fn); root.addWidget(b)
        self.stroke_width = self._double_spin(0, 50, 0.5, 1)
        sf = QFormLayout(); sf.addRow("Stroke width", self.stroke_width); root.addLayout(sf)
        self.apply_button = QPushButton("Apply properties")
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
        file_menu = self.menuBar().addMenu("File")
        for label, callback, shortcut in [
            ("New", self.new_document, "Ctrl+N"), ("Open project…", self.open_project, "Ctrl+O"),
            ("Save project…", self.save_project, "Ctrl+S"), ("Export BMP…", self.export_bmp, "Ctrl+E")]:
            action = QAction(label, self); action.setShortcut(shortcut)
            action.triggered.connect(callback); file_menu.addAction(action)
        edit_menu = self.menuBar().addMenu("Edit")
        for label, callback, shortcut in [
            ("Undo", self.undo_stack.undo, "Ctrl+Z"), ("Redo", self.undo_stack.redo, "Ctrl+Shift+Z")]:
            action = QAction(label, self); action.setShortcut(shortcut)
            action.triggered.connect(callback); edit_menu.addAction(action)

    def _add_starter_hint(self):
        item = self.scene.addText("YOUR LOGO")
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
            self._push_snapshot(before, "Move object")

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
                      "name": str(item.data(0) or "Layer"), "locked": bool(item.data(1)),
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
        value, ok = QInputDialog.getText(self, "Add text", "Text:")
        if not ok or not value: return
        item = self.scene.addText(value)
        item.setDefaultTextColor(WHITE); item.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        item.setPos(10, 10); self._add(item, "Text", "Add text")

    def add_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif)")
        if not path: return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Import failed", "Unsupported or damaged image."); return
        item = self.scene.addPixmap(pix)
        if pix.width() > W or pix.height() > H:
            item.setScale(min(W / pix.width(), H / pix.height()))
        item.setPos(0, 0); self._add(item, Path(path).name, "Import image")

    def add_rectangle(self):
        item = self.scene.addRect(QRectF(0, 0, 80, 36), QPen(WHITE, 1), QBrush(Qt.BrushStyle.NoBrush))
        item.setPos(10, 10); self._add(item, "Rectangle", "Add rectangle")

    def add_ellipse(self):
        item = self.scene.addEllipse(QRectF(0, 0, 48, 32), QPen(WHITE, 1), QBrush(Qt.BrushStyle.NoBrush))
        item.setPos(10, 10); self._add(item, "Ellipse", "Add ellipse")

    def add_line(self):
        item = self.scene.addLine(0, 0, 80, 0, QPen(WHITE, 1))
        item.setPos(10, 10); self._add(item, "Line", "Add line")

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
        self._push_snapshot(before, "Duplicate object")

    def refresh_layers(self):
        self.layers.blockSignals(True); self.layers.clear()
        for item in sorted(self.scene.items(), key=lambda obj: obj.zValue(), reverse=True):
            entry = QListWidgetItem(("🔒 " if item.data(1) else "") + str(item.data(0) or "Layer"))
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
        self._push_snapshot(before, "Toggle layer visibility")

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
        self._push_snapshot(before, "Edit properties")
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
            self._color_action("Fill color", item.brush().color(),
                               lambda obj, c: obj.setBrush(QBrush(c)))

    def choose_stroke(self):
        item = self._selected()
        if isinstance(item, (QGraphicsRectItem, QGraphicsEllipseItem, QGraphicsLineItem)):
            def set_color(obj, c):
                p = obj.pen(); p.setColor(c); obj.setPen(p)
            self._color_action("Stroke color", item.pen().color(), set_color)

    def choose_text_color(self):
        item = self._selected()
        if isinstance(item, QGraphicsTextItem):
            self._color_action("Text color", item.defaultTextColor(),
                               lambda obj, c: obj.setDefaultTextColor(c))

    def choose_font(self):
        item = self._selected()
        if not isinstance(item, QGraphicsTextItem): return
        font, ok = QFontDialog.getFont(item.font(), self, "Text font")
        if ok:
            before = self.snapshot(); item.setFont(font)
            self._push_snapshot(before, "Change font")

    def edit_text(self):
        item = self._selected()
        if not isinstance(item, QGraphicsTextItem): return
        value, ok = QInputDialog.getMultiLineText(self, "Edit text", "Text:", item.toPlainText())
        if ok:
            before = self.snapshot()
            item.setPlainText(value)
            self._push_snapshot(before, "Edit text")
            self.selection_changed()

    def _change_z(self, delta):
        item = self._selected()
        if item is None: return
        before = self.snapshot()
        ordered = sorted(self.scene.items(), key=lambda obj: obj.zValue())
        index = ordered.index(item); target = max(0, min(len(ordered)-1, index + delta))
        ordered.pop(index); ordered.insert(target, item)
        for z, obj in enumerate(ordered): obj.setZValue(z)
        self.refresh_layers(); self._push_snapshot(before, "Reorder layer")

    def layer_up(self): self._change_z(1)
    def layer_down(self): self._change_z(-1)

    def rename_layer(self):
        item = self._selected()
        if item is None: return
        name, ok = QInputDialog.getText(self, "Rename layer", "Name:", text=str(item.data(0)))
        if ok and name.strip():
            before = self.snapshot(); item.setData(0, name.strip())
            self.refresh_layers(); self._push_snapshot(before, "Rename layer")

    def toggle_lock(self):
        item = self._selected()
        if item is None: return
        before = self.snapshot(); locked = not bool(item.data(1))
        item.setData(1, locked)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, not locked)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.refresh_layers(); self._push_snapshot(before, "Lock layer" if locked else "Unlock layer")

    def delete_layer(self):
        item = self._selected()
        if item is None: return
        before = self.snapshot(); self.scene.removeItem(item)
        self.refresh_layers(); self._push_snapshot(before, "Delete layer")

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
        path, _ = QFileDialog.getSaveFileName(self, "Save Betaflight BMP", "bootlogo.bmp", "Bitmap (*.bmp)")
        if not path: return
        if not path.lower().endswith(".bmp"): path += ".bmp"
        image = dialog.converted()
        image.save(path, format="BMP")
        check = Image.open(path).convert("RGB")
        colors = set(check.getdata())
        if check.size != (W, H) or not colors.issubset(ALLOWED):
            QMessageBox.critical(self, "Export failed", "BMP validation failed."); return
        QMessageBox.information(self, "Export complete",
            f"Saved and validated:\n{path}\n288 × 72 px · {len(colors)} colors\nGreen is transparent.")

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save project", "logo.bflogo.json",
                                               "BF Logo Project (*.bflogo.json)")
        if not path: return
        if not path.lower().endswith(".bflogo.json"): path += ".bflogo.json"
        payload = {"format": "bf-boot-logo-project", "version": PROJECT_VERSION,
                   "canvas": [W, H], "layers": self.snapshot()}
        try: Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc: QMessageBox.critical(self, "Save failed", str(exc))

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", "", "BF Logo Project (*.bflogo.json *.json)")
        if not path: return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if payload.get("format") != "bf-boot-logo-project" or payload.get("canvas") != [W, H]:
                raise ValueError("Unsupported project format or canvas size.")
            if not isinstance(payload.get("layers"), list): raise ValueError("Invalid layers list.")
            for layer in payload["layers"]:
                if layer.get("type") not in {"text", "image", "rect", "ellipse", "line"}:
                    raise ValueError("Project contains an unsupported layer.")
            self.restore_snapshot(payload["layers"]); self.undo_stack.clear()
        except Exception as exc: QMessageBox.critical(self, "Open failed", str(exc))

    def new_document(self):
        if QMessageBox.question(self, "New project", "Clear the current canvas?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        before = self.snapshot(); self.scene.clear(); self._push_snapshot(before, "New document")
        self.refresh_layers()

    def closeEvent(self, event):
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("BF Boot Logo Creator")
    window = LogoEditor(); window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

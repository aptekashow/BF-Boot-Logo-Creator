from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import Qt, QRectF, QPointF, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import (
    QAction, QColor, QBrush, QPen, QPixmap, QImage, QPainter,
    QFont, QUndoCommand, QUndoStack
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QGraphicsView, QGraphicsScene,
    QGraphicsPixmapItem, QGraphicsTextItem, QGraphicsRectItem,
    QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsItem,
    QFileDialog, QMessageBox, QDockWidget, QListWidget, QListWidgetItem,
    QToolBar, QInputDialog, QColorDialog, QSpinBox, QLabel, QVBoxLayout,
    QHBoxLayout, QPushButton, QComboBox, QFormLayout, QDialog, QDialogButtonBox
)

W, H = 288, 72
GREEN = QColor(0, 255, 0)
BLACK = QColor(0, 0, 0)
WHITE = QColor(255, 255, 255)
PROJECT_VERSION = 1


class LogoScene(QGraphicsScene):
    def __init__(self):
        super().__init__(0, 0, W, H)
        self.setBackgroundBrush(QBrush(GREEN))
        self.setSceneRect(0, 0, W, H)
        self.selectionChanged.connect(self._selection_changed)

    def _selection_changed(self):
        pass


class LogoView(QGraphicsView):
    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor(35, 38, 44))
        self.setMinimumSize(650, 240)
        self.scale(2.8, 2.8)

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)


class SnapshotCommand(QUndoCommand):
    """Undo/redo a complete scene snapshot. Snapshots are small at 288x72."""
    def __init__(self, window, before, after, text):
        super().__init__(text)
        self.window = window
        self.before = before
        self.after = after

    def undo(self):
        self.window.restore_snapshot(self.before)

    def redo(self):
        self.window.restore_snapshot(self.after)


class LogoEditor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BF Boot Logo Creator")
        self.resize(1250, 760)
        self.scene = LogoScene()
        self.view = LogoView(self.scene)
        self.undo_stack = QUndoStack(self)
        self._restoring = False
        self._build_ui()
        self._build_actions()
        self._add_starter_hint()

    def _build_ui(self):
        self.setCentralWidget(self.view)
        dock = QDockWidget("Layers", self)
        dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.layers = QListWidget()
        self.layers.currentRowChanged.connect(self.select_layer)
        self.layers.itemChanged.connect(self.layer_visibility_changed)
        layout.addWidget(self.layers)
        buttons = QHBoxLayout()
        for label, callback in [
            ("↑", self.layer_up), ("↓", self.layer_down),
            ("Rename", self.rename_layer), ("Delete", self.delete_layer)
        ]:
            b = QPushButton(label)
            b.clicked.connect(callback)
            buttons.addWidget(b)
        layout.addLayout(buttons)
        dock.setWidget(panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

        toolbar = QToolBar("Tools")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        for label, callback in [
            ("Text", self.add_text), ("Image", self.add_image),
            ("Rectangle", self.add_rectangle), ("Ellipse", self.add_ellipse),
            ("Line", self.add_line), ("Undo", self.undo_stack.undo),
            ("Redo", self.undo_stack.redo), ("Export BMP", self.export_bmp)
        ]:
            action = QAction(label, self)
            action.triggered.connect(callback)
            toolbar.addAction(action)

        self.statusBar().showMessage("Canvas: 288 × 72 px | Green = transparent")

    def _build_actions(self):
        file_menu = self.menuBar().addMenu("File")
        for label, callback, shortcut in [
            ("New", self.new_document, "Ctrl+N"),
            ("Open project…", self.open_project, "Ctrl+O"),
            ("Save project…", self.save_project, "Ctrl+S"),
            ("Export Betaflight BMP…", self.export_bmp, "Ctrl+E"),
        ]:
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            file_menu.addAction(action)
        edit_menu = self.menuBar().addMenu("Edit")
        for label, callback, shortcut in [
            ("Undo", self.undo_stack.undo, "Ctrl+Z"),
            ("Redo", self.undo_stack.redo, "Ctrl+Shift+Z"),
        ]:
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            edit_menu.addAction(action)

    def _add_starter_hint(self):
        item = self.scene.addText("BETAFIGHT  •  YOUR LOGO")
        item.setDefaultTextColor(WHITE)
        item.setFont(QFont("Arial", 15, QFont.Weight.Bold))
        item.setPos(28, 23)
        self._make_editable(item, "Text")
        self.refresh_layers()

    def _make_editable(self, item, name):
        item.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
            QGraphicsItem.GraphicsItemFlag.ItemIsFocusable
        )
        item.setData(0, name)
        item.setData(1, True)
        item.setZValue(self._next_z())
        return item

    def _next_z(self):
        values = [i.zValue() for i in self.scene.items()]
        return max(values, default=0) + 1

    def _selected(self):
        items = self.scene.selectedItems()
        return items[0] if items else None

    def _push_snapshot(self, before, label):
        if self._restoring:
            return
        after = self.snapshot()
        if before != after:
            self.undo_stack.push(SnapshotCommand(self, before, after, label))

    def snapshot(self):
        data = []
        for item in sorted(self.scene.items(), key=lambda x: x.zValue()):
            if isinstance(item, QGraphicsTextItem):
                data.append({
                    "type": "text", "text": item.toPlainText(),
                    "x": item.x(), "y": item.y(), "z": item.zValue(),
                    "color": item.defaultTextColor().name(),
                    "font": item.font().toString(), "visible": item.isVisible()
                })
            elif isinstance(item, QGraphicsPixmapItem):
                ba = QByteArray()
                buffer = QBuffer(ba)
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                item.pixmap().save(buffer, "PNG")
                data.append({
                    "type": "image", "png": base64.b64encode(bytes(ba)).decode("ascii"),
                    "x": item.x(), "y": item.y(), "z": item.zValue(),
                    "sx": item.scale(), "visible": item.isVisible()
                })
            elif isinstance(item, QGraphicsRectItem):
                r = item.rect()
                data.append({
                    "type": "rect", "x": item.x(), "y": item.y(), "z": item.zValue(),
                    "w": r.width(), "h": r.height(), "fill": item.brush().color().name(),
                    "stroke": item.pen().color().name(), "sw": item.pen().widthF(),
                    "visible": item.isVisible()
                })
            elif isinstance(item, QGraphicsEllipseItem):
                r = item.rect()
                data.append({
                    "type": "ellipse", "x": item.x(), "y": item.y(), "z": item.zValue(),
                    "w": r.width(), "h": r.height(), "fill": item.brush().color().name(),
                    "stroke": item.pen().color().name(), "sw": item.pen().widthF(),
                    "visible": item.isVisible()
                })
            elif isinstance(item, QGraphicsLineItem):
                line = item.line()
                data.append({
                    "type": "line", "x": item.x(), "y": item.y(), "z": item.zValue(),
                    "x1": line.x1(), "y1": line.y1(), "x2": line.x2(), "y2": line.y2(),
                    "stroke": item.pen().color().name(), "sw": item.pen().widthF(),
                    "visible": item.isVisible()
                })
        return data

    def restore_snapshot(self, data):
        self._restoring = True
        self.scene.clear()
        for d in data:
            t = d["type"]
            if t == "text":
                item = self.scene.addText(d["text"])
                item.setDefaultTextColor(QColor(d["color"]))
                font = QFont()
                font.fromString(d["font"])
                item.setFont(font)
            elif t == "image":
                raw = base64.b64decode(d["png"])
                pix = QPixmap()
                pix.loadFromData(raw, "PNG")
                item = self.scene.addPixmap(pix)
                item.setScale(d.get("sx", 1))
            elif t in ("rect", "ellipse"):
                rect = QRectF(0, 0, d["w"], d["h"])
                if t == "rect":
                    item = self.scene.addRect(rect)
                else:
                    item = self.scene.addEllipse(rect)
                item.setBrush(QBrush(QColor(d["fill"])))
                item.setPen(QPen(QColor(d["stroke"]), d["sw"]))
            elif t == "line":
                item = self.scene.addLine(d["x1"], d["y1"], d["x2"], d["y2"])
                item.setPen(QPen(QColor(d["stroke"]), d["sw"]))
            else:
                continue
            item.setPos(d["x"], d["y"])
            item.setZValue(d["z"])
            item.setVisible(d.get("visible", True))
            self._make_editable(item, t.title())
            item.setZValue(d["z"])
        self._restoring = False
        self.refresh_layers()

    def _add_item(self, item, label):
        before = self.snapshot()
        self._make_editable(item, label)
        self.refresh_layers()
        self._push_snapshot(before, "Add " + label)

    def add_text(self):
        text, ok = QInputDialog.getText(self, "Add text", "Text:")
        if not ok or not text:
            return
        before = self.snapshot()
        item = self.scene.addText(text)
        item.setDefaultTextColor(WHITE)
        item.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        item.setPos(10, 10)
        self._make_editable(item, "Text")
        self.refresh_layers()
        self._push_snapshot(before, "Add text")

    def add_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Image error", "Could not open this image.")
            return
        before = self.snapshot()
        item = self.scene.addPixmap(pix)
        if pix.width() > W or pix.height() > H:
            item.setScale(min(W / pix.width(), H / pix.height()))
        item.setPos(0, 0)
        self._make_editable(item, Path(path).name)
        self.refresh_layers()
        self._push_snapshot(before, "Import image")

    def _shape_style(self):
        return QPen(WHITE, 1), QBrush(Qt.BrushStyle.NoBrush)

    def add_rectangle(self):
        before = self.snapshot()
        pen, brush = self._shape_style()
        item = self.scene.addRect(QRectF(0, 0, 80, 36), pen, brush)
        item.setPos(10, 10)
        self._add_item(item, "Rectangle")
        self._push_snapshot(before, "Add rectangle")

    def add_ellipse(self):
        before = self.snapshot()
        pen, brush = self._shape_style()
        item = self.scene.addEllipse(QRectF(0, 0, 48, 32), pen, brush)
        item.setPos(10, 10)
        self._add_item(item, "Ellipse")
        self._push_snapshot(before, "Add ellipse")

    def add_line(self):
        before = self.snapshot()
        item = self.scene.addLine(0, 0, 80, 0, QPen(WHITE, 1))
        item.setPos(10, 10)
        self._add_item(item, "Line")
        self._push_snapshot(before, "Add line")

    def refresh_layers(self):
        self.layers.blockSignals(True)
        self.layers.clear()
        items = sorted(self.scene.items(), key=lambda x: x.zValue(), reverse=True)
        for item in items:
            name = str(item.data(0) or type(item).__name__)
            entry = QListWidgetItem(name)
            entry.setData(Qt.ItemDataRole.UserRole, item)
            entry.setCheckState(Qt.CheckState.Checked if item.isVisible() else Qt.CheckState.Unchecked)
            self.layers.addItem(entry)
            if item.isSelected():
                self.layers.setCurrentItem(entry)
        self.layers.blockSignals(False)

    def layer_visibility_changed(self, entry):
        item = entry.data(Qt.ItemDataRole.UserRole)
        if item is not None:
            item.setVisible(entry.checkState() == Qt.CheckState.Checked)

    def select_layer(self, row):
        self.scene.clearSelection()
        if row < 0:
            return
        entry = self.layers.item(row)
        item = entry.data(Qt.ItemDataRole.UserRole)
        if item:
            item.setSelected(True)

    def layer_up(self):
        self._change_z(1)

    def layer_down(self):
        self._change_z(-1)

    def _change_z(self, delta):
        item = self._selected()
        if not item:
            return
        before = self.snapshot()
        item.setZValue(item.zValue() + delta * 10)
        self.refresh_layers()
        self._push_snapshot(before, "Reorder layer")

    def rename_layer(self):
        item = self._selected()
        if not item:
            return
        name, ok = QInputDialog.getText(self, "Rename layer", "Name:", text=str(item.data(0) or "Layer"))
        if ok and name:
            item.setData(0, name)
            self.refresh_layers()

    def delete_layer(self):
        item = self._selected()
        if not item:
            return
        before = self.snapshot()
        self.scene.removeItem(item)
        self.refresh_layers()
        self._push_snapshot(before, "Delete layer")

    def export_image(self):
        image = QImage(W, H, QImage.Format.Format_RGB32)
        image.fill(GREEN)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, False)
        self.scene.render(painter, QRectF(0, 0, W, H), QRectF(0, 0, W, H))
        painter.end()
        return image

    def export_bmp(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Betaflight boot logo", "bootlogo.bmp", "Bitmap (*.bmp)")
        if not path:
            return
        qimg = self.export_image().convertToFormat(QImage.Format.Format_RGB32)
        out = Image.new("RGB", (W, H))
        pixels = []
        # Read pixels through Qt instead of relying on platform-specific byte order.
        for y in range(H):
            for x in range(W):
                color = qimg.pixelColor(x, y)
                r, g, b = color.red(), color.green(), color.blue()
                choices = [
                    (r*r + g*g + b*b, (0, 0, 0)),
                    ((255-r)**2 + (255-g)**2 + (255-b)**2, (255, 255, 255)),
                    (r*r + (255-g)**2 + b*b, (0, 255, 0)),
                ]
                pixels.append(min(choices, key=lambda choice: choice[0])[1])
        out.putdata(pixels)
        out.save(path, format="BMP")
        check = Image.open(path).convert("RGB")
        palette = set(check.getdata())
        allowed = {(0, 0, 0), (255, 255, 255), (0, 255, 0)}
        if check.size != (W, H) or not palette.issubset(allowed):
            QMessageBox.critical(self, "Export validation failed", "The exported file did not pass validation.")
            return
        QMessageBox.information(self, "Export complete", f"Saved and validated:\n{path}\n288 × 72 px\nColors: {len(palette)} (black / white / green)")

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save project", "logo.bflogo.json", "BF Logo Project (*.bflogo.json)")
        if not path:
            return
        payload = {"format": "bf-boot-logo-project", "version": PROJECT_VERSION, "canvas": [W, H], "layers": self.snapshot()}
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open project", "", "BF Logo Project (*.bflogo.json *.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if payload.get("format") != "bf-boot-logo-project" or payload.get("canvas") != [W, H]:
                raise ValueError("This is not a supported 288×72 BF Logo project.")
            self.restore_snapshot(payload["layers"])
            self.undo_stack.clear()
        except Exception as exc:
            QMessageBox.critical(self, "Open failed", str(exc))

    def new_document(self):
        if QMessageBox.question(self, "New project", "Clear the current canvas?") != QMessageBox.StandardButton.Yes:
            return
        self.scene.clear()
        self.undo_stack.clear()
        self.refresh_layers()

    def closeEvent(self, event):
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("BF Boot Logo Creator")
    window = LogoEditor()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

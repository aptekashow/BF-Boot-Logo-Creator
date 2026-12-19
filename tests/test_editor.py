import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QGraphicsRectItem
from PySide6.QtGui import QColor

from main import LogoEditor, ExportDialog, W, H, ALLOWED


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # Reuse one native Qt window for the whole suite. Repeated construction
        # and destruction of QGraphicsScene windows is unstable on Windows CI.
        cls.window = LogoEditor()
        cls.initial_state = cls.window.snapshot()

    @classmethod
    def tearDownClass(cls):
        window = cls.window
        window.scene.selectionChanged.disconnect(window.selection_changed)
        window.close()
        window.deleteLater()
        cls.app.processEvents()

    def setUp(self):
        self.window = self.__class__.window
        self.window.restore_snapshot(self.__class__.initial_state)
        self.window.undo_stack.clear()
        self.window.scene.clearSelection()
        top = max(self.window.scene.items(), key=lambda obj: obj.zValue())
        top.setSelected(True)
        self.window.refresh_layers()

    def tearDown(self):
        self.window.hide()

    def test_canvas_and_initial_layer(self):
        self.assertEqual((W, H), (288, 72))
        state = self.window.snapshot()
        self.assertEqual(len(state), 1)
        self.assertEqual(state[0]["name"], "Text")
        self.assertEqual(self.window.layers.item(0).text(), "Текст")

    def test_snapshot_preserves_name_transform_and_visibility(self):
        item = self.window._selected()
        item.setData(0, "Brand mark")
        item.setPos(17, 9)
        item.setRotation(27)
        item.setScale(1.5)
        item.setVisible(False)
        state = self.window.snapshot()
        self.window.restore_snapshot([])
        self.window.restore_snapshot(state)
        restored = self.window.scene.items()[0]
        self.assertEqual(restored.data(0), "Brand mark")
        self.assertAlmostEqual(restored.x(), 17)
        self.assertAlmostEqual(restored.rotation(), 27)
        self.assertAlmostEqual(restored.scale(), 1.5)
        self.assertFalse(restored.isVisible())

    def test_undo_redo_restores_layer_metadata(self):
        item = self.window._selected()
        before = self.window.snapshot()
        item.setData(0, "Renamed")
        item.setPos(21, 11)
        self.window._push_snapshot(before, "Test edit")
        self.assertEqual(self.window.snapshot()[0]["name"], "Renamed")
        self.window.undo_stack.undo()
        self.assertEqual(self.window.snapshot()[0]["name"], "Text")
        self.window.undo_stack.redo()
        self.assertEqual(self.window.snapshot()[0]["name"], "Renamed")
        self.assertAlmostEqual(self.window.snapshot()[0]["x"], 21)

    def test_shapes_are_editable_and_round_trip(self):
        self.window.add_rectangle()
        state = self.window.snapshot()
        self.assertEqual(state[-1]["type"], "rect")
        self.window.restore_snapshot(state)
        self.assertTrue(any(isinstance(item, QGraphicsRectItem)
                            for item in self.window.scene.items()))

    def test_export_preview_modes_use_only_supported_colors(self):
        dialog = ExportDialog(self.window, self.window.export_image())
        try:
            for mode in ("nearest", "threshold", "dither"):
                index = dialog.mode.findData(mode)
                dialog.mode.setCurrentIndex(index)
                result = dialog.converted()
                self.assertEqual(result.size, (W, H))
                self.assertTrue(set(result.getdata()).issubset(ALLOWED))
        finally:
            dialog.close()

    def test_canvas_export_size_and_transparency_key(self):
        image = self.window.export_image()
        self.assertEqual((image.width(), image.height()), (288, 72))
        self.assertEqual(image.pixelColor(0, 0), QColor(0, 255, 0))


if __name__ == "__main__":
    unittest.main()

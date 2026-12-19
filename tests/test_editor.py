import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor

from main import LogoEditor, W, H


class EditorSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = LogoEditor()

    def tearDown(self):
        self.window.close()

    def test_canvas_dimensions_and_starter_layer(self):
        self.assertEqual((W, H), (288, 72))
        self.assertEqual(len(self.window.snapshot()), 1)

    def test_snapshot_round_trip(self):
        original = self.window.snapshot()
        self.window.restore_snapshot([])
        self.assertEqual(self.window.snapshot(), [])
        self.window.restore_snapshot(original)
        self.assertEqual(len(self.window.snapshot()), 1)

    def test_export_is_exact_size(self):
        image = self.window.export_image()
        self.assertEqual((image.width(), image.height()), (288, 72))
        self.assertEqual(image.pixelColor(0, 0), QColor(0, 255, 0))


if __name__ == "__main__":
    unittest.main()

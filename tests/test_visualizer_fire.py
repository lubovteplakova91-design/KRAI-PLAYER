from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import QApplication

from krai_player.ui.widgets import NeonVisualizerWidget


def test_fire_flame_visualizer_is_registered_and_renders_energy():
    app = QApplication.instance() or QApplication([])
    widget = NeonVisualizerWidget()
    widget.resize(720, 220)
    widget.set_style("fire")
    assert widget.style_name == "fire"
    assert NeonVisualizerWidget.STYLE_LABELS["fire"] == "FIRE / FLAME"

    # Use distinct FFT levels so the rendered flame heights must vary.
    widget.bars = [0.08 + ((index * 7) % 29) / 34 for index in range(32)]
    widget._phase = 1.37
    image = QImage(720, 220, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    widget._draw_fire(painter, image.width(), image.height())
    painter.end()

    fire_pixels = 0
    for y in range(32, image.height() - 20):
        for x in range(16, image.width() - 16):
            pixel = image.pixelColor(x, y)
            if pixel.red() > pixel.green() > pixel.blue() and pixel.alpha() > 0:
                fire_pixels += 1
    assert fire_pixels > 500

    widget.close()
    app.processEvents()

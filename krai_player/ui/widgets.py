import os
import math
from PySide6.QtCore import Qt, Signal, QTimer, QRectF, QPointF, QEvent
from PySide6.QtGui import QPainter, QColor, QLinearGradient, QRadialGradient, QPixmap, QFont, QBrush, QPen, QPainterPath, QPolygonF
from PySide6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGraphicsDropShadowEffect, QSplashScreen
)


def apply_neon_glow(widget: QWidget, color: str = "#C7D2DC", blur: int = 24):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setColor(QColor(color))
    effect.setOffset(0, 0)
    widget.setGraphicsEffect(effect)


def format_ms(ms: int) -> str:
    if ms <= 0:
        return "00:00"
    total_sec = ms // 1000
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


class PremiumIconButton(QPushButton):
    """Circular machined-chrome control with a double silver rim and raised glyph."""

    def __init__(self, icon_name: str, parent=None):
        super().__init__("", parent)
        self.icon_name = icon_name
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def set_icon_name(self, icon_name: str):
        if self.icon_name != icon_name:
            self.icon_name = icon_name
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        side = float(min(self.width(), self.height()))
        if side < 8:
            painter.end()
            return

        cx, cy = self.width() / 2.0, self.height() / 2.0
        pressed = self.isDown()
        hovered = self.underMouse()
        checked = self.isCheckable() and self.isChecked()
        dim = 1.0 if self.isEnabled() else 0.44
        outer_r = side * 0.455
        outer = QRectF(cx - outer_r, cy - outer_r, outer_r * 2, outer_r * 2)

        # Floating shadow and optional cold glow.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, int(190 * dim)))
        painter.drawEllipse(outer.translated(0, side * 0.035))
        if hovered or checked:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(235, 243, 248, 54 if hovered else 42),
                                max(1.0, side * 0.045)))
            painter.drawEllipse(outer.adjusted(-side * 0.018, -side * 0.018,
                                               side * 0.018, side * 0.018))

        # First chrome edge.
        rim = QLinearGradient(0, outer.top(), 0, outer.bottom())
        for stop, color in (
            (0.00, "#FAFCFD"), (0.09, "#7E8991"), (0.19, "#242B30"),
            (0.31, "#E2E8EC"), (0.48, "#66717A"), (0.63, "#F5F8F9"),
            (0.80, "#2F373D"), (0.94, "#DDE3E7"), (1.00, "#5B656D")
        ):
            rim.setColorAt(stop, QColor(color))
        painter.setBrush(QBrush(rim))
        painter.setPen(QPen(QColor(245, 249, 251, int(220 * dim)),
                            max(0.8, side * 0.012)))
        painter.drawEllipse(outer)

        # Dark channel between the two polished lips.
        groove = outer.adjusted(side * 0.047, side * 0.047,
                                -side * 0.047, -side * 0.047)
        groove_grad = QLinearGradient(0, groove.top(), 0, groove.bottom())
        groove_grad.setColorAt(0.0, QColor("#0F1317"))
        groove_grad.setColorAt(0.34, QColor("#515B63"))
        groove_grad.setColorAt(0.58, QColor("#090D10"))
        groove_grad.setColorAt(1.0, QColor("#404A52"))
        painter.setBrush(QBrush(groove_grad))
        painter.setPen(QPen(QColor(5, 8, 10, int(230 * dim)),
                            max(0.7, side * 0.009)))
        painter.drawEllipse(groove)

        # Second, raised chrome edge.
        inner = outer.adjusted(side * 0.082, side * 0.082,
                               -side * 0.082, -side * 0.082)
        inner_grad = QLinearGradient(0, inner.top(), 0, inner.bottom())
        for stop, color in (
            (0.0, "#F8FAFB"), (0.18, "#646F77"), (0.42, "#E0E6EA"),
            (0.66, "#3E474E"), (0.88, "#E8EDF0"), (1.0, "#4D575F")
        ):
            inner_grad.setColorAt(stop, QColor(color))
        painter.setBrush(QBrush(inner_grad))
        painter.setPen(QPen(QColor(231, 237, 241, int(220 * dim)),
                            max(0.65, side * 0.010)))
        painter.drawEllipse(inner)

        # Radially shaded, brushed dark-steel center.
        face = inner.adjusted(side * 0.050, side * 0.050,
                              -side * 0.050, -side * 0.050)
        if pressed:
            face.translate(0, side * 0.012)
        face_grad = QRadialGradient(QPointF(cx - side * 0.10,
                                             cy - side * 0.13 + (side * 0.012 if pressed else 0)),
                                    side * 0.53)
        face_grad.setColorAt(0.0, QColor("#535B61" if not pressed else "#3A4147"))
        face_grad.setColorAt(0.40, QColor("#272D32"))
        face_grad.setColorAt(0.76, QColor("#14191D"))
        face_grad.setColorAt(1.0, QColor("#070A0D"))
        painter.setBrush(QBrush(face_grad))
        painter.setPen(QPen(QColor(5, 8, 10, int(235 * dim)),
                            max(0.6, side * 0.010)))
        painter.drawEllipse(face)

        # Fine radial brushing, clipped to the center disc.
        painter.save()
        clip = QPainterPath()
        clip.addEllipse(face)
        painter.setClipPath(clip)
        ray_radius = face.width() * 0.49
        for index in range(84):
            angle = math.tau * index / 84.0
            painter.setPen(QPen(QColor(219, 228, 234,
                                       int((10 + (index % 5) * 3) * dim)),
                                max(0.30, side * 0.006)))
            start = QPointF(cx, cy + (side * 0.012 if pressed else 0))
            finish = QPointF(cx + math.cos(angle) * ray_radius,
                             start.y() + math.sin(angle) * ray_radius)
            painter.drawLine(start, finish)
        painter.restore()

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, int(76 * dim)),
                            max(0.55, side * 0.008)))
        painter.drawEllipse(outer.adjusted(side * 0.025, side * 0.025,
                                           -side * 0.025, -side * 0.025))
        painter.setPen(QPen(QColor(3, 6, 8, int(215 * dim)),
                            max(0.55, side * 0.008)))
        painter.drawEllipse(face.adjusted(-side * 0.012, -side * 0.012,
                                          side * 0.012, side * 0.012))

        # Embossed silver pictograms.
        scale = side * 0.285
        glyph_gradient = QLinearGradient(0, cy - scale, 0, cy + scale)
        glyph_gradient.setColorAt(0.0, QColor("#FFFFFF"))
        glyph_gradient.setColorAt(0.34, QColor("#E1E7EB"))
        glyph_gradient.setColorAt(0.70, QColor("#9BA6AE"))
        glyph_gradient.setColorAt(1.0, QColor("#F6F9FA"))
        glyph_brush = QBrush(glyph_gradient)
        glyph_pen = QPen(glyph_brush, max(1.0, scale * 0.13),
                         Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

        def path_from(points, close=True):
            path = QPainterPath()
            if points:
                path.moveTo(points[0])
                for point in points[1:]:
                    path.lineTo(point)
                if close:
                    path.closeSubpath()
            return path

        def fill_glyph(path):
            painter.save()
            painter.translate(side * 0.012, side * 0.020)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, int(190 * dim)))
            painter.drawPath(path)
            painter.restore()
            painter.setBrush(glyph_brush)
            painter.setPen(QPen(QColor(14, 19, 23, int(230 * dim)),
                                max(0.55, scale * 0.035)))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(255, 255, 255, int(105 * dim)),
                                max(0.45, scale * 0.018)))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)

        def stroke_glyph(path, width=None):
            stroke_width = width or max(1.2, scale * 0.13)
            painter.save()
            painter.translate(side * 0.012, side * 0.020)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(0, 0, 0, int(200 * dim)),
                                stroke_width * 1.35, Qt.SolidLine,
                                Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
            painter.restore()
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(glyph_brush, stroke_width, Qt.SolidLine,
                                Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)

        def triangle(points):
            fill_glyph(path_from(points))

        name = self.icon_name
        if name == "play":
            triangle([
                QPointF(cx - scale * 0.46, cy - scale * 0.78),
                QPointF(cx - scale * 0.46, cy + scale * 0.78),
                QPointF(cx + scale * 0.82, cy),
            ])
        elif name == "pause":
            bar_w = scale * 0.34
            for x in (cx - scale * 0.58, cx + scale * 0.17):
                bar = QPainterPath()
                bar.addRoundedRect(QRectF(x, cy - scale * 0.76, bar_w,
                                          scale * 1.52), scale * 0.07,
                                   scale * 0.07)
                fill_glyph(bar)
        elif name in ("previous", "next"):
            if name == "previous":
                triangle([QPointF(cx + scale * .22, cy - scale * .70),
                          QPointF(cx + scale * .22, cy + scale * .70),
                          QPointF(cx - scale * .38, cy)])
                triangle([QPointF(cx + scale * .76, cy - scale * .70),
                          QPointF(cx + scale * .76, cy + scale * .70),
                          QPointF(cx + scale * .16, cy)])
            else:
                triangle([QPointF(cx - scale * .22, cy - scale * .70),
                          QPointF(cx - scale * .22, cy + scale * .70),
                          QPointF(cx + scale * .38, cy)])
                triangle([QPointF(cx - scale * .76, cy - scale * .70),
                          QPointF(cx - scale * .76, cy + scale * .70),
                          QPointF(cx - scale * .16, cy)])
        elif name in ("repeat", "repeat-one", "repeat-all"):
            upper = QPainterPath()
            upper.moveTo(cx - scale * .78, cy - scale * .06)
            upper.cubicTo(cx - scale * .77, cy - scale * .64,
                          cx - scale * .28, cy - scale * .68,
                          cx + scale * .53, cy - scale * .47)
            lower = QPainterPath()
            lower.moveTo(cx + scale * .78, cy + scale * .06)
            lower.cubicTo(cx + scale * .77, cy + scale * .64,
                          cx + scale * .28, cy + scale * .68,
                          cx - scale * .53, cy + scale * .47)
            stroke_glyph(upper, scale * .15)
            stroke_glyph(lower, scale * .15)
            triangle([QPointF(cx + scale * .78, cy - scale * .47),
                      QPointF(cx + scale * .26, cy - scale * .78),
                      QPointF(cx + scale * .28, cy - scale * .16)])
            triangle([QPointF(cx - scale * .78, cy + scale * .47),
                      QPointF(cx - scale * .26, cy + scale * .78),
                      QPointF(cx - scale * .28, cy + scale * .16)])
            if name == "repeat-one":
                painter.setPen(QPen(QColor(18, 23, 27, int(220 * dim)), 1))
                painter.setBrush(QColor("#E3E9ED"))
                painter.drawEllipse(QPointF(cx, cy), scale * .28, scale * .28)
                painter.setPen(QColor("#1F272C"))
                painter.setFont(QFont("Segoe UI", max(6, int(scale * .52)), QFont.Bold))
                painter.drawText(QRectF(cx - scale * .22, cy - scale * .25,
                                        scale * .44, scale * .50), Qt.AlignCenter, "1")
            elif name == "repeat-all":
                painter.setPen(QColor("#F5F8FA"))
                painter.setFont(QFont("Segoe UI", max(4, int(scale * .28)), QFont.Bold))
                painter.drawText(QRectF(cx - scale * .35, cy - scale * .17,
                                        scale * .70, scale * .34), Qt.AlignCenter, "ALL")
        elif name == "shuffle":
            first = QPainterPath()
            first.moveTo(cx - scale * .92, cy - scale * .62)
            first.cubicTo(cx - scale * .16, cy - scale * .62,
                          cx - scale * .12, cy + scale * .62,
                          cx + scale * .92, cy + scale * .62)
            second = QPainterPath()
            second.moveTo(cx - scale * .92, cy + scale * .62)
            second.cubicTo(cx - scale * .12, cy + scale * .62,
                           cx - scale * .16, cy - scale * .62,
                           cx + scale * .92, cy - scale * .62)
            stroke_glyph(first, scale * .13)
            stroke_glyph(second, scale * .13)
            triangle([QPointF(cx + scale * .92, cy - scale * .62),
                      QPointF(cx + scale * .48, cy - scale * .83),
                      QPointF(cx + scale * .54, cy - scale * .34)])
            triangle([QPointF(cx + scale * .92, cy + scale * .62),
                      QPointF(cx + scale * .48, cy + scale * .83),
                      QPointF(cx + scale * .54, cy + scale * .34)])
        elif name == "crossfade":
            first = QPainterPath()
            first.moveTo(cx - scale * .90, cy - scale * .62)
            first.cubicTo(cx - scale * .12, cy - scale * .62,
                          cx - scale * .12, cy + scale * .62,
                          cx + scale * .90, cy + scale * .62)
            second = QPainterPath()
            second.moveTo(cx - scale * .90, cy + scale * .62)
            second.cubicTo(cx - scale * .12, cy + scale * .62,
                           cx - scale * .12, cy - scale * .62,
                           cx + scale * .90, cy - scale * .62)
            stroke_glyph(first, scale * .12)
            stroke_glyph(second, scale * .12)
        elif name in ("volume", "muted"):
            horn = path_from([
                QPointF(cx - scale * .95, cy - scale * .34),
                QPointF(cx - scale * .45, cy - scale * .34),
                QPointF(cx + scale * .12, cy - scale * .78),
                QPointF(cx + scale * .12, cy + scale * .78),
                QPointF(cx - scale * .45, cy + scale * .34),
                QPointF(cx - scale * .95, cy + scale * .34),
            ])
            fill_glyph(horn)
            if name == "volume":
                arc1 = QPainterPath()
                arc1.moveTo(cx + scale * .26, cy - scale * .44)
                arc1.cubicTo(cx + scale * .72, cy - scale * .22,
                             cx + scale * .72, cy + scale * .22,
                             cx + scale * .26, cy + scale * .44)
                arc2 = QPainterPath()
                arc2.moveTo(cx + scale * .43, cy - scale * .75)
                arc2.cubicTo(cx + scale * 1.16, cy - scale * .38,
                             cx + scale * 1.16, cy + scale * .38,
                             cx + scale * .43, cy + scale * .75)
                stroke_glyph(arc1, scale * .12)
                stroke_glyph(arc2, scale * .105)
            else:
                cross = QPainterPath()
                cross.moveTo(cx + scale * .38, cy - scale * .40)
                cross.lineTo(cx + scale * .92, cy + scale * .40)
                cross.moveTo(cx + scale * .92, cy - scale * .40)
                cross.lineTo(cx + scale * .38, cy + scale * .40)
                stroke_glyph(cross, scale * .13)
        elif name == "more":
            for offset in (-scale * .48, 0.0, scale * .48):
                painter.setPen(QPen(QColor(10, 15, 19, int(200 * dim)), 1))
                painter.setBrush(glyph_brush)
                painter.drawEllipse(QPointF(cx + offset, cy),
                                    scale * .15, scale * .15)
        elif name in ("mini", "restore"):
            back = QPainterPath()
            back.addRect(QRectF(cx - scale * .56, cy - scale * .70,
                                scale * .94, scale * .90))
            front = QPainterPath()
            front.addRect(QRectF(cx - scale * .16, cy - scale * .20,
                                 scale * .94, scale * .90))
            stroke_glyph(back, scale * .105)
            stroke_glyph(front, scale * .105)
        elif name in ("minimize", "minimise"):
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(cx - scale * .83, cy - scale * .08,
                                      scale * 1.66, scale * .16),
                               scale * .08, scale * .08)
            fill_glyph(bar)
        elif name == "fullscreen-exit":
            corners = QPainterPath()
            corners.moveTo(cx - scale * .78, cy - scale * .30)
            corners.lineTo(cx - scale * .30, cy - scale * .30)
            corners.lineTo(cx - scale * .30, cy - scale * .78)
            corners.moveTo(cx + scale * .78, cy + scale * .30)
            corners.lineTo(cx + scale * .30, cy + scale * .30)
            corners.lineTo(cx + scale * .30, cy + scale * .78)
            corners.moveTo(cx + scale * .78, cy - scale * .30)
            corners.lineTo(cx + scale * .30, cy - scale * .30)
            corners.lineTo(cx + scale * .30, cy - scale * .78)
            corners.moveTo(cx - scale * .78, cy + scale * .30)
            corners.lineTo(cx - scale * .30, cy + scale * .30)
            corners.lineTo(cx - scale * .30, cy + scale * .78)
            stroke_glyph(corners, scale * .10)
        elif name == "playlist":
            for offset in (-scale * .50, 0.0, scale * .50):
                painter.setPen(Qt.NoPen)
                painter.setBrush(glyph_brush)
                painter.drawEllipse(QPointF(cx - scale * .65, cy + offset),
                                    scale * .10, scale * .10)
                line = QPainterPath()
                line.moveTo(cx - scale * .34, cy + offset)
                line.lineTo(cx + scale * .72, cy + offset)
                stroke_glyph(line, scale * .12)
        elif name == "playlist-add":
            base = QPainterPath()
            base.moveTo(cx - scale * .35, cy - scale * .45)
            base.lineTo(cx + scale * .55, cy - scale * .45)
            base.moveTo(cx - scale * .35, cy)
            base.lineTo(cx + scale * .30, cy)
            stroke_glyph(base, scale * .12)
            plus = QPainterPath()
            plus.moveTo(cx + scale * .35, cy + scale * .42)
            plus.lineTo(cx + scale * .95, cy + scale * .42)
            plus.moveTo(cx + scale * .65, cy + scale * .12)
            plus.lineTo(cx + scale * .65, cy + scale * .72)
            stroke_glyph(plus, scale * .14)
        elif name == "settings":
            painter.setBrush(Qt.NoBrush)
            painter.setPen(glyph_pen)
            painter.drawEllipse(QPointF(cx, cy), scale * .56, scale * .56)
            painter.drawEllipse(QPointF(cx, cy), scale * .19, scale * .19)
            for index in range(8):
                angle = math.tau * index / 8.0
                painter.drawLine(
                    QPointF(cx + math.cos(angle) * scale * .56,
                            cy + math.sin(angle) * scale * .56),
                    QPointF(cx + math.cos(angle) * scale * .86,
                            cy + math.sin(angle) * scale * .86)
                )
        elif name == "info":
            painter.setPen(glyph_pen)
            painter.setFont(QFont("Segoe UI", max(10, int(scale * 1.45)), QFont.Bold))
            painter.drawText(QRectF(cx - scale * .55, cy - scale * .84,
                                    scale * 1.10, scale * 1.68), Qt.AlignCenter, "i")
        elif name == "bars":
            for index, height_factor in enumerate((.42, .70, 1.0, .80)):
                x = cx - scale * .76 + index * scale * .44
                bar = QPainterPath()
                bar.addRoundedRect(QRectF(x, cy + scale * .52 - height_factor * scale,
                                          scale * .26, height_factor * scale),
                                   scale * .04, scale * .04)
                fill_glyph(bar)

        painter.end()


class NeonVisualizerWidget(QWidget):
    """Multi-style, live 32-band FFT visualizer with a smooth 60 FPS render loop."""

    STYLE_LABELS = {
        "metal": "PREMIUM SPECTRUM",
        "waves": "LIQUID WAVES",
        "pulse": "BASS PULSE",
        "neon": "NEON WAVE",
        "glass": "GLASS SPECTRUM",
        "classic": "CLASSIC EQ",
        "circular": "CIRCULAR",
        "particles": "PARTICLES",
        "minimal": "MINIMAL",
        "mirror": "MIRROR SPECTRUM",
        "waveform": "WAVEFORM",
        "fire": "FIRE",
        "speaker": "SPEAKER",
        "aurora": "AURORA",
        "radial": "RADIAL PULSE",
    }

    style_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bars = [0.015] * 32
        self._target_bars = [0.015] * 32
        self.peaks = [0.015] * 32
        self._bass_energy = 0.015
        self._bass_pulse = 0.0
        self._previous_bass_input = 0.015
        self._phase = 0.0
        self._style = "metal"
        self._fullscreen_callback = None
        self._playback_active = False
        self.setMinimumHeight(116)
        self.setMinimumWidth(260)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        # Keep the visualizer itself in the mouse sequence so Qt delivers
        # mouseDoubleClickEvent here instead of propagating clicks to its parent.
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Двойной щелчок — полноэкранный режим")

        self._animation_timer = QTimer(self)
        self._animation_timer.setTimerType(Qt.PreciseTimer)
        self._animation_timer.setInterval(16)
        self._animation_timer.timeout.connect(self._advance_animation)

    @property
    def style_name(self):
        return self._style

    def set_style(self, style_name: str):
        style_name = str(style_name).lower().strip()
        if style_name not in self.STYLE_LABELS:
            style_name = "metal"
        if self._style == style_name:
            return
        self._style = style_name
        self.style_changed.emit(style_name)
        self.update()

    def set_fullscreen_callback(self, callback):
        self._fullscreen_callback = callback

    def set_playback_active(self, active: bool):
        """Animate only during playback; smoothly settle and freeze on pause."""
        active = bool(active)
        if active == self._playback_active:
            return
        self._playback_active = active
        if active:
            self._animation_timer.start()
        else:
            self._target_bars = [0.015] * 32
            # Run only long enough to fade the spectrum and peak holds to rest.
            if (
                any(value > 0.016 for value in self.bars + self.peaks)
                or self._bass_energy > 0.016
                or self._bass_pulse > 0.001
            ):
                self._animation_timer.start()
            else:
                self._animation_timer.stop()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            # QWidget's default handler ignores presses, allowing them to
            # propagate to the host and breaking the visualizer's double-click.
            self.setFocus(Qt.MouseFocusReason)
            event.accept()
            return
        super().mousePressEvent(event)

    def event(self, event):
        # Handle the double-click at the QWidget event-dispatch level. This is
        # deliberately independent of the paint path and survives reparenting
        # into the dedicated fullscreen window.
        if (
            event.type() == QEvent.MouseButtonDblClick
            and event.button() == Qt.LeftButton
            and self._fullscreen_callback
        ):
            event.accept()
            QTimer.singleShot(0, self._fullscreen_callback)
            return True
        return super().event(event)

    def mouseDoubleClickEvent(self, event):
        # Keep a direct handler as a fallback for platform plugins that route
        # the event through the specialized virtual handler.
        if event.button() == Qt.LeftButton and self._fullscreen_callback:
            event.accept()
            QTimer.singleShot(0, self._fullscreen_callback)
            return
        super().mouseDoubleClickEvent(event)

    def update_bars(self, values: list[float]):
        normalized = []
        for value in list(values or [])[:32]:
            try:
                number = float(value)
                if not math.isfinite(number):
                    number = 0.015
            except (TypeError, ValueError):
                number = 0.015
            normalized.append(max(0.015, min(1.0, number)))
        normalized.extend([0.015] * (32 - len(normalized)))
        self._target_bars = normalized if self._playback_active else [0.015] * 32

    def _advance_animation(self):
        changed = False
        for index, target in enumerate(self._target_bars):
            current = self.bars[index]
            delta = target - current
            factor = 0.34 if delta > 0 else 0.15
            updated = current + delta * factor
            if abs(updated - current) > 0.0007:
                changed = True
            self.bars[index] = updated

            peak = self.peaks[index]
            if updated >= peak:
                next_peak = updated
            else:
                next_peak = max(updated, peak - 0.012)
            if abs(next_peak - peak) > 0.0007:
                changed = True
            self.peaks[index] = next_peak

        # Use the incoming low-frequency signal for a quick beat impulse,
        # while a separate envelope keeps the visual response smooth.
        bass_sample = max(
            sum(self._target_bars[:5]) / 5.0,
            max(self._target_bars[:3]) * 0.82,
        )
        bass_target = min(1.0, bass_sample * 1.35)
        bass_rise = max(0.0, bass_sample - self._previous_bass_input)
        self._bass_pulse = max(
            min(1.0, bass_rise * 3.2),
            self._bass_pulse * 0.84,
        )
        self._previous_bass_input = bass_sample
        self._bass_energy += (bass_target - self._bass_energy) * (
            0.48 if bass_target > self._bass_energy else 0.13
        )
        if self._playback_active:
            self._phase = (self._phase + 0.022 + self._bass_energy * 0.018) % (math.pi * 200)

        # Once the pause fade has settled, stop the timer completely: no idle
        # beat pulses, moving waves, or periodic repainting while playback is stopped.
        settled = (
            not self._playback_active
            and max(self.bars + self.peaks) <= 0.016
            and self._bass_energy <= 0.017
            and self._bass_pulse <= 0.001
        )
        if settled:
            self.bars = [0.015] * 32
            self.peaks = [0.015] * 32
            self._bass_energy = 0.015
            self._bass_pulse = 0.0
            self._previous_bass_input = 0.015
            self._animation_timer.stop()

        # Keep the liquid and bass styles flowing between FFT packets while playing.
        if self.isVisible() and (changed or self._playback_active):
            self.update()

    def _draw_glass_background(self, painter, w, h):
        background = QLinearGradient(0, 0, w, h)
        background.setColorAt(0.0, QColor(35, 44, 53, 242))
        background.setColorAt(0.48, QColor(13, 19, 25, 246))
        background.setColorAt(1.0, QColor(5, 9, 14, 250))
        painter.setPen(QPen(QColor(210, 224, 235, 78), 1.0))
        painter.setBrush(QBrush(background))
        painter.drawRoundedRect(QRectF(1, 1, max(0, w - 2), max(0, h - 2)), 17, 17)

        highlight = QLinearGradient(0, 1, 0, min(54, h))
        highlight.setColorAt(0.0, QColor(255, 255, 255, 24))
        highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(highlight))
        painter.drawRoundedRect(QRectF(2, 2, max(0, w - 4), min(52, h - 4)), 15, 15)

    def _draw_header(self, painter, w):
        painter.setPen(QColor(213, 224, 233, 190))
        painter.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
        painter.drawText(
            QRectF(18, 8, max(130, w - 36), 15),
            Qt.AlignLeft | Qt.AlignVCenter,
            "KRAI  /  " + self.STYLE_LABELS[self._style],
        )
        painter.setPen(QColor(174, 191, 204, 120))
        painter.setFont(QFont("Segoe UI", 7, QFont.Medium))
        painter.drawText(
            QRectF(w - 118, 8, 100, 15),
            Qt.AlignRight | Qt.AlignVCenter,
            "LIVE  •  32-BAND FFT",
        )

    def _draw_metal_spectrum(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 30.0, 23.0
        plot_w = max(1.0, w - left - right)
        plot_h = max(12.0, h - top - bottom)
        base_y = top + plot_h
        for fraction in (0.25, 0.50, 0.75):
            y = top + plot_h * fraction
            painter.setPen(QPen(QColor(190, 207, 220, 22), 1, Qt.DotLine))
            painter.drawLine(QPointF(left, y), QPointF(w - right, y))

        gap = max(2.0, min(4.0, plot_w * 0.004))
        bar_w = max(2.0, (plot_w - gap * 31) / 32.0)
        for index, value in enumerate(self.bars):
            x = left + index * (bar_w + gap)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(135, 153, 167, 28))
            painter.drawRoundedRect(QRectF(x, top, bar_w, plot_h), 2.5, 2.5)

            bar_h = max(2.0, value * plot_h)
            y = base_y - bar_h
            gradient = QLinearGradient(x, base_y, x + bar_w, y)
            gradient.setColorAt(0.0, QColor(86, 105, 121, 218))
            gradient.setColorAt(0.52, QColor(174, 191, 205, 244))
            gradient.setColorAt(1.0, QColor(250, 253, 255, 255))
            painter.setBrush(QBrush(gradient))
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), 2.5, 2.5)

            peak_y = base_y - self.peaks[index] * plot_h
            painter.setBrush(QColor(248, 251, 253, 224))
            painter.drawRoundedRect(
                QRectF(x, max(top, peak_y - 1.1), bar_w, 2.2), 1.0, 1.0
            )

        if h > 180:
            painter.setPen(QColor(174, 191, 204, 135))
            painter.setFont(QFont("Segoe UI", 8, QFont.Medium))
            painter.drawText(QRectF(left, h - 18, 60, 12), Qt.AlignLeft, "35 Hz")
            painter.drawText(QRectF(w / 2 - 30, h - 18, 60, 12), Qt.AlignCenter, "1 kHz")
            painter.drawText(QRectF(w - right - 60, h - 18, 60, 12), Qt.AlignRight, "17 kHz")

        sweep_x = left + ((self._phase * 34.0) % max(1.0, plot_w))
        sweep = QLinearGradient(sweep_x - 20, 0, sweep_x + 20, 0)
        sweep.setColorAt(0.0, QColor(255, 255, 255, 0))
        sweep.setColorAt(0.5, QColor(238, 246, 252, 22))
        sweep.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(sweep))
        painter.drawRect(QRectF(left, top, plot_w, plot_h))

    def _draw_liquid_waves(self, painter, w, h):
        left, right, top, bottom = 22.0, 22.0, 34.0, 24.0
        plot_w = max(1.0, w - left - right)
        plot_h = max(20.0, h - top - bottom)
        base_y = top + plot_h * 0.58

        for fraction in (0.25, 0.50, 0.75):
            y = top + plot_h * fraction
            painter.setPen(QPen(QColor(191, 208, 221, 22), 1, Qt.DotLine))
            painter.drawLine(QPointF(left, y), QPointF(w - right, y))

        samples = max(90, min(220, int(plot_w / 4)))
        layer_specs = [
            (0.00, 0.60, 0.23, QColor(106, 128, 145, 54)),
            (1.45, 0.82, 0.16, QColor(180, 198, 211, 52)),
            (2.70, 1.02, 0.10, QColor(235, 243, 249, 40)),
        ]
        for layer, (phase_offset, amplitude_scale, base_scale, fill_color) in enumerate(layer_specs):
            path = QPainterPath()
            path.moveTo(left, base_y)
            points = []
            for sample in range(samples + 1):
                fraction = sample / samples
                band_pos = fraction * 31.0
                low = int(band_pos)
                high = min(31, low + 1)
                blend = band_pos - low
                energy = self.bars[low] * (1.0 - blend) + self.bars[high] * blend
                wave = (
                    math.sin(fraction * math.pi * (2.25 + layer * 0.28) + self._phase * 1.35 + phase_offset)
                    + 0.34 * math.sin(fraction * math.pi * 5.2 - self._phase * 0.72 + phase_offset * 0.6)
                )
                envelope = base_scale + energy * amplitude_scale
                y = base_y - wave * plot_h * envelope * 0.43
                points.append(QPointF(left + fraction * plot_w, y))
            for point in points:
                path.lineTo(point)
            path.lineTo(w - right, base_y)
            path.closeSubpath()

            fill = QLinearGradient(0, top, 0, top + plot_h)
            fill.setColorAt(0.0, QColor(fill_color.red(), fill_color.green(), fill_color.blue(), fill_color.alpha()))
            fill.setColorAt(1.0, QColor(52, 68, 81, 8))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(fill))
            painter.drawPath(path)

            outline = QPainterPath()
            if points:
                outline.moveTo(points[0])
                for point in points[1:]:
                    outline.lineTo(point)
            line_color = QColor(213, 226, 236, 178 if layer == 1 else 112)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(line_color, 1.7 if layer == 1 else 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(outline)

        painter.setPen(QColor(204, 218, 229, 135))
        painter.setFont(QFont("Segoe UI", 8, QFont.Medium))
        painter.drawText(QRectF(left, h - 18, plot_w, 12), Qt.AlignCenter, "LOW FREQUENCY  —  HIGH FREQUENCY")

    def _draw_bass_pulse(self, painter, w, h):
        cx, cy = w / 2.0, h / 2.0 + 8.0
        outer = max(28.0, min(w, h) * 0.245)
        bass = min(1.0, self._bass_energy * 0.78 + self._bass_pulse * 0.90)
        breathing = 0.025 * math.sin(self._phase * 2.0)
        pulse = 1.0 + self._bass_energy * 0.12 + self._bass_pulse * 0.27 + breathing
        ring = outer * pulse

        painter.setBrush(Qt.NoBrush)
        burst_alpha = int(32 + self._bass_pulse * 105)
        burst_radius = ring * (1.52 + self._bass_pulse * 0.20)
        painter.setPen(QPen(QColor(197, 213, 225, burst_alpha), 1.0 + self._bass_pulse * 2.0))
        painter.drawEllipse(QPointF(cx, cy), burst_radius, burst_radius)
        painter.setPen(QPen(QColor(214, 228, 238, int(64 + bass * 70)), 1.0 + bass * 1.2))
        painter.drawEllipse(QPointF(cx, cy), ring * 1.34, ring * 1.34)

        for index in range(64):
            angle = (math.tau * index / 64.0) - self._phase * 0.10
            energy = self.bars[index % 32]
            inner_r = ring * 1.12
            outer_r = inner_r + 5.0 + energy * min(w, h) * 0.19
            start = QPointF(cx + math.cos(angle) * inner_r, cy + math.sin(angle) * inner_r)
            finish = QPointF(cx + math.cos(angle) * outer_r, cy + math.sin(angle) * outer_r)
            alpha = int(125 + energy * 120 + self._bass_pulse * 45)
            painter.setPen(QPen(QColor(203, 218, 229, min(255, alpha)), 2.0 + energy * 1.25 + self._bass_pulse * 1.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(start, finish)

        core_radius = ring * (0.82 + self._bass_pulse * 0.035)
        glow = QRadialGradient(QPointF(cx - core_radius * 0.24, cy - core_radius * 0.30), core_radius * (1.85 + self._bass_pulse * 0.18))
        glow.setColorAt(0.0, QColor(244, 249, 253, 245))
        glow.setColorAt(0.22, QColor(169, 188, 203, 238))
        glow.setColorAt(0.62, QColor(65, 81, 96, 235))
        glow.setColorAt(1.0, QColor(12, 19, 26, 245))
        painter.setPen(QPen(QColor(237, 245, 251, 190), 1.6 + self._bass_pulse * 1.5))
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(cx, cy), core_radius, core_radius)

        inner_ring = core_radius * (1.18 + bass * 0.14)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(239, 246, 251, int(120 + bass * 90)), 1.2 + self._bass_pulse * 1.5))
        painter.drawEllipse(QPointF(cx, cy), inner_ring, inner_ring)

        painter.setPen(QColor(18, 27, 35, 238))
        logo_font = QFont("Segoe UI", max(11, int(core_radius * 0.34)), QFont.Black)
        painter.setFont(logo_font)
        logo_height = painter.fontMetrics().height() + 6
        logo_rect = QRectF(
            cx - core_radius * 0.90,
            cy - logo_height / 2.0,
            core_radius * 1.80,
            logo_height,
        )
        painter.drawText(logo_rect, Qt.AlignCenter | Qt.TextSingleLine, "KRAI")
        if h > 180:
            painter.setPen(QColor(235, 243, 249, 210))
            painter.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
            painter.drawText(QRectF(cx - 65, cy + core_radius + 12, 130, 15), Qt.AlignCenter, "BASS  /  LIVE")

    def _draw_neon_wave(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 34.0, 22.0
        plot_w, plot_h = max(1.0, w-left-right), max(1.0, h-top-bottom)
        base_y = top + plot_h * 0.55
        colors = [(48, 225, 255), (126, 112, 255), (238, 92, 220)]
        for layer, color in enumerate(colors):
            path = QPainterPath()
            points = []
            count = max(90, min(220, int(plot_w / 3)))
            for i in range(count + 1):
                f = i / count
                pos = f * 31
                lo = int(pos)
                hi = min(31, lo + 1)
                energy = self.bars[lo] * (1 - (pos-lo)) + self.bars[hi] * (pos-lo)
                wave = math.sin(f * math.pi * (2.0 + layer) + self._phase * (1.0 + layer*.12) + layer*1.7)
                y = base_y - wave * plot_h * (.10 + energy * (.25 + layer*.025))
                points.append(QPointF(left + f*plot_w, y))
            path.moveTo(points[0])
            for point in points[1:]:
                path.lineTo(point)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(*color, 65), 7.0 if layer == 0 else 4.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(*color, 235), 1.8 if layer == 0 else 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)

    def _draw_glass_spectrum(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 32.0, 20.0
        plot_w, plot_h = max(1.0, w-left-right), max(1.0, h-top-bottom)
        gap = max(3.0, min(7.0, plot_w*.008))
        bar_w = max(3.0, (plot_w-gap*31)/32)
        for i, value in enumerate(self.bars):
            x = left + i*(bar_w+gap)
            bh = max(3.0, value*plot_h)
            y = top+plot_h-bh
            rect = QRectF(x, y, bar_w, bh)
            grad = QLinearGradient(x, y, x+bar_w, y+bh)
            grad.setColorAt(0, QColor(238, 248, 255, 205))
            grad.setColorAt(.45, QColor(139, 190, 218, 125))
            grad.setColorAt(1, QColor(65, 103, 128, 75))
            painter.setPen(QPen(QColor(225, 244, 255, 110), 1))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(rect, bar_w*.42, bar_w*.42)
            painter.setPen(QPen(QColor(255,255,255,100), 1))
            painter.drawLine(QPointF(x+bar_w*.25, y+3), QPointF(x+bar_w*.25, top+plot_h-3))

    def _draw_classic_eq(self, painter, w, h):
        left, right, top, bottom = 20.0, 20.0, 34.0, 22.0
        plot_w, plot_h = max(1.0,w-left-right), max(1.0,h-top-bottom)
        columns = 16
        gap = max(5.0, plot_w*.012)
        bar_w = max(4.0,(plot_w-gap*(columns-1))/columns)
        for i in range(columns):
            energy = self.bars[min(31, i*2)]*.55 + self.bars[min(31, i*2+1)]*.45
            segments = 12
            seg_gap = 2.0
            seg_h = max(2.0,(plot_h-seg_gap*(segments-1))/segments)
            lit = int(energy*segments+.5)
            x = left+i*(bar_w+gap)
            for j in range(segments):
                y = top+plot_h-(j+1)*seg_h-j*seg_gap
                active = j < lit
                if active:
                    color = QColor(224, 239, 249, 235) if j > 8 else QColor(135, 174, 199, 225)
                else:
                    color = QColor(125, 145, 160, 30)
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(x,y,bar_w,seg_h),2,2)

    def _draw_circular(self, painter, w, h):
        cx, cy = w/2.0, h/2.0+5.0
        radius = max(24.0, min(w,h)*.25)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(190,211,226,40),1.0))
        painter.drawEllipse(QPointF(cx,cy),radius,radius)
        count = 96
        for i in range(count):
            angle = math.tau*i/count-self._phase*.12
            energy = self.bars[int(i*32/count)]
            inner = radius+5
            outer = inner+4+energy*min(w,h)*.20
            a = QPointF(cx+math.cos(angle)*inner,cy+math.sin(angle)*inner)
            b = QPointF(cx+math.cos(angle)*outer,cy+math.sin(angle)*outer)
            alpha = int(100+energy*150)
            painter.setPen(QPen(QColor(183,211,230,alpha),1.5+energy*2.0,Qt.SolidLine,Qt.RoundCap))
            painter.drawLine(a,b)
        core = QRadialGradient(QPointF(cx-radius*.25,cy-radius*.3),radius*1.5)
        core.setColorAt(0,QColor(232,242,250,225))
        core.setColorAt(.55,QColor(86,111,130,180))
        core.setColorAt(1,QColor(12,19,26,220))
        painter.setPen(QPen(QColor(235,245,251,150),1.2))
        painter.setBrush(QBrush(core))
        painter.drawEllipse(QPointF(cx,cy),radius*.72,radius*.72)
        painter.setPen(QColor(20,29,37,240))
        logo_font = QFont("Segoe UI", max(10, int(radius * .24)), QFont.Black)
        painter.setFont(logo_font)
        logo_height = painter.fontMetrics().height() + 6
        logo_rect = QRectF(
            cx - radius * .80,
            cy - logo_height / 2.0,
            radius * 1.60,
            logo_height,
        )
        painter.drawText(logo_rect, Qt.AlignCenter | Qt.TextSingleLine, "KRAI")

    def _draw_particles(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 32.0, 18.0
        plot_w, plot_h = max(1.0,w-left-right), max(1.0,h-top-bottom)
        for i in range(32):
            energy = self.bars[i]
            x = left+(i+.5)*plot_w/32
            for j in range(5):
                threshold = (j+1)/5
                if energy < threshold*.78:
                    continue
                drift = math.sin(self._phase*1.7+i*.83+j*1.9)*3.0
                y = top+plot_h-(j+1)*plot_h/5-drift
                size = 1.8+energy*3.4
                alpha = int(75+energy*160)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(192,220,239,alpha))
                painter.drawEllipse(QPointF(x+drift,y),size,size)

    def _draw_mirror(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 34.0, 18.0
        plot_w = max(1.0, w - left - right)
        mid = top + max(1.0, h - top - bottom) / 2.0
        gap = max(2.0, min(5.0, plot_w * 0.005))
        bar_w = max(2.0, (plot_w - gap * 31) / 32.0)
        half_h = max(1.0, (h - top - bottom) * 0.46)
        for index, value in enumerate(self.bars):
            x = left + index * (bar_w + gap)
            bh = max(1.5, value * half_h)
            gradient = QLinearGradient(x, mid - bh, x, mid + bh)
            gradient.setColorAt(0.0, QColor(246, 250, 253, 238))
            gradient.setColorAt(0.48, QColor(154, 177, 194, 225))
            gradient.setColorAt(1.0, QColor(83, 105, 121, 218))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(gradient))
            painter.drawRoundedRect(QRectF(x, mid - bh, bar_w, bh - 1), 2, 2)
            painter.drawRoundedRect(QRectF(x, mid + 1, bar_w, bh - 1), 2, 2)
            peak = self.peaks[index] * half_h
            painter.setPen(QPen(QColor(247, 251, 254, 190), 1.0))
            painter.drawLine(QPointF(x, mid - peak), QPointF(x + bar_w, mid - peak))
        painter.setPen(QPen(QColor(215, 228, 238, 70), 1.0))
        painter.drawLine(QPointF(left, mid), QPointF(w - right, mid))

    def _draw_waveform(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 34.0, 20.0
        plot_w, plot_h = max(1.0, w - left - right), max(1.0, h - top - bottom)
        mid = top + plot_h * 0.5
        path = QPainterPath()
        mirror = QPainterPath()
        for index, value in enumerate(self.bars):
            x = left + index * plot_w / 31.0
            displacement = (value - 0.08) * plot_h * 0.42
            ripple = math.sin(self._phase * 1.8 + index * 0.38) * value * 3.0
            y1, y2 = mid - displacement - ripple, mid + displacement + ripple
            if index == 0:
                path.moveTo(x, y1)
                mirror.moveTo(x, y2)
            else:
                path.lineTo(x, y1)
                mirror.lineTo(x, y2)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(190, 211, 226, 42), 8.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)
        painter.drawPath(mirror)
        painter.setPen(QPen(QColor(238, 246, 251, 225), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(147, 177, 198, 205), 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(mirror)
        painter.setPen(QPen(QColor(200, 217, 229, 55), 1.0, Qt.DotLine))
        painter.drawLine(QPointF(left, mid), QPointF(w - right, mid))

    def _draw_fire(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 34.0, 18.0
        plot_w, plot_h = max(1.0, w - left - right), max(1.0, h - top - bottom)
        gap = max(2.0, min(5.0, plot_w * 0.005))
        bar_w = max(2.0, (plot_w - gap * 31) / 32.0)
        base = top + plot_h
        for index, value in enumerate(self.bars):
            x = left + index * (bar_w + gap)
            flame_h = max(2.0, value * plot_h * (0.72 + 0.18 * math.sin(self._phase * 2.0 + index)))
            y = base - flame_h
            flame = QLinearGradient(x, base, x, y)
            flame.setColorAt(0.0, QColor(126, 67, 45, 220))
            flame.setColorAt(0.42, QColor(218, 125, 64, 230))
            flame.setColorAt(0.78, QColor(250, 201, 126, 238))
            flame.setColorAt(1.0, QColor(255, 246, 220, 245))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(flame))
            painter.drawRoundedRect(QRectF(x, y, bar_w, flame_h), bar_w * 0.42, bar_w * 0.42)
            peak_y = base - self.peaks[index] * plot_h
            painter.setPen(QPen(QColor(255, 238, 205, 190), 1.0))
            painter.drawLine(QPointF(x, peak_y), QPointF(x + bar_w, peak_y))

    def _draw_speaker(self, painter, w, h):
        cx, cy = w / 2.0, h / 2.0 + 8.0
        radius = max(25.0, min(w, h) * 0.23)
        bass = min(1.0, self._bass_energy * 0.8 + self._bass_pulse * 0.9)
        for ring_index in range(3):
            ring = radius * (1.35 + ring_index * 0.48 + bass * 0.10)
            alpha = max(20, int(115 - ring_index * 28 + bass * 70))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(202, 220, 233, alpha), 1.2 + bass * 1.2))
            painter.drawEllipse(QPointF(cx, cy), ring, ring)
        glow = QRadialGradient(QPointF(cx - radius * 0.2, cy - radius * 0.25), radius * 1.5)
        glow.setColorAt(0.0, QColor(250, 253, 255, 245))
        glow.setColorAt(0.42, QColor(158, 181, 198, 230))
        glow.setColorAt(1.0, QColor(24, 35, 45, 245))
        painter.setBrush(QBrush(glow))
        painter.setPen(QPen(QColor(235, 244, 250, 190), 1.5))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)
        for index in range(32):
            angle = math.tau * index / 32.0 - math.pi / 2
            energy = self.bars[index]
            inner = radius * 1.18
            outer = inner + 5.0 + energy * min(w, h) * 0.16
            painter.setPen(QPen(QColor(218, 232, 241, int(90 + energy * 150)), 1.5 + energy * 2.0, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(cx + math.cos(angle) * inner, cy + math.sin(angle) * inner), QPointF(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer))
        painter.setPen(QColor(20, 29, 37, 240))
        painter.setFont(QFont("Segoe UI", max(10, int(radius * 0.28)), QFont.Black))
        painter.drawText(QRectF(cx - radius * 0.8, cy - 14, radius * 1.6, 28), Qt.AlignCenter, "KRAI")

    def _draw_aurora(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 34.0, 20.0
        plot_w, plot_h = max(1.0, w - left - right), max(1.0, h - top - bottom)
        for layer in range(4):
            path = QPainterPath()
            points = []
            samples = max(90, min(220, int(plot_w / 3)))
            for sample in range(samples + 1):
                fraction = sample / samples
                pos = fraction * 31.0
                low = int(pos)
                high = min(31, low + 1)
                blend = pos - low
                energy = self.bars[low] * (1.0 - blend) + self.bars[high] * blend
                wave = math.sin(fraction * math.pi * (1.8 + layer * 0.24) + self._phase * (0.7 + layer * 0.12) + layer * 1.3)
                y = top + plot_h * (0.55 - wave * (0.12 + energy * 0.35) - layer * 0.045)
                points.append(QPointF(left + fraction * plot_w, y))
            path.moveTo(points[0])
            for point in points[1:]:
                path.lineTo(point)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(170 + layer * 18, 194 + layer * 12, 214 + layer * 8, 34), 10.0 - layer * 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(210 + layer * 10, 226 + layer * 7, 239, 110 + layer * 20), 1.0 + layer * 0.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)

    def _draw_radial(self, painter, w, h):
        cx, cy = w / 2.0, h / 2.0 + 5.0
        base = max(20.0, min(w, h) * 0.22)
        painter.setBrush(Qt.NoBrush)
        for ring_index in range(4):
            ring = base * (0.55 + ring_index * 0.42 + self._bass_pulse * 0.04)
            painter.setPen(QPen(QColor(194, 214, 228, 35 + ring_index * 12), 1.0))
            painter.drawEllipse(QPointF(cx, cy), ring, ring)
        for index, value in enumerate(self.bars):
            angle = math.tau * index / 32.0 - self._phase * 0.08
            inner = base * 0.70
            outer = inner + 7.0 + value * min(w, h) * 0.28
            start = QPointF(cx + math.cos(angle) * inner, cy + math.sin(angle) * inner)
            finish = QPointF(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer)
            painter.setPen(QPen(QColor(208, 225, 237, int(100 + value * 150)), 2.0 + value * 1.6, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(start, finish)
        painter.setPen(QColor(229, 239, 246, 190))
        painter.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
        painter.drawText(QRectF(cx - 48, cy - 8, 96, 16), Qt.AlignCenter, "KRAI  •  FFT")

    def _draw_minimal(self, painter, w, h):
        left, right, top, bottom = 18.0, 18.0, 38.0, 26.0
        plot_w, plot_h = max(1.0,w-left-right), max(1.0,h-top-bottom)
        base = top+plot_h*.68
        path = QPainterPath()
        for i,value in enumerate(self.bars):
            x=left+i*plot_w/31
            y=base-value*plot_h*.62
            if i==0: path.moveTo(x,y)
            else: path.lineTo(x,y)
        painter.setPen(QPen(QColor(218,232,242,35),7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        painter.setPen(QPen(QColor(224,237,246,225),1.7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(193,211,225,85),1,Qt.DotLine))
        painter.drawLine(QPointF(left,base),QPointF(w-right,base))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        w, h = self.width(), self.height()
        self._draw_glass_background(painter, w, h)
        self._draw_header(painter, w)

        content = painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(7, 25, max(0, w - 14), max(0, h - 32)), 12, 12)
        painter.setClipPath(clip)
        renderers = {
            "metal": self._draw_metal_spectrum,
            "waves": self._draw_liquid_waves,
            "pulse": self._draw_bass_pulse,
            "neon": self._draw_neon_wave,
            "glass": self._draw_glass_spectrum,
            "classic": self._draw_classic_eq,
            "circular": self._draw_circular,
            "particles": self._draw_particles,
            "minimal": self._draw_minimal,
            "mirror": self._draw_mirror,
            "waveform": self._draw_waveform,
            "fire": self._draw_fire,
            "speaker": self._draw_speaker,
            "aurora": self._draw_aurora,
            "radial": self._draw_radial,
        }
        renderers.get(self._style, self._draw_metal_spectrum)(painter, w, h)
        painter.restore()
        painter.end()


class NeonToast(QFrame):
    def __init__(self, parent: QWidget, text: str, is_error: bool = False):
        super().__init__(parent)
        border_col = "#F43F5E" if is_error else "#C7D2DC"
        self.setStyleSheet(f"""
            QFrame {{
                background-color: rgba(28, 36, 44, 248);
                border: 1px solid {border_col};
                border-radius: 12px;
                padding: 10px 16px;
            }}
            QLabel {{ color: #FFFFFF; font-weight: 600; font-size: 13px; border: none; }}
        """)
        lay = QHBoxLayout(self)
        lay.addWidget(QLabel(f"{'⚠' if is_error else '✦'}  {text}"))
        self.adjustSize()
        self.move(max(20, parent.width() - self.width() - 28), max(20, parent.height() - self.height() - 110))
        self.show()
        QTimer.singleShot(3600, self.deleteLater)


class KraiSplashScreen(QSplashScreen):
    def __init__(self, logo_path: str):
        pm = QPixmap(560, 320)
        pm.fill(QColor("#07050E"))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        grad = QLinearGradient(0, 0, 560, 320)
        grad.setColorAt(0.0, QColor("#111820"))
        grad.setColorAt(0.5, QColor("#29343E"))
        grad.setColorAt(1.0, QColor("#10161C"))
        painter.fillRect(0, 0, 560, 320, grad)
        painter.setPen(QPen(QColor("#C7D2DC"), 2))
        painter.drawRoundedRect(4, 4, 552, 312, 18, 18)
        if os.path.exists(logo_path):
            painter.drawPixmap(222, 36, QPixmap(logo_path).scaled(116, 116, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        painter.setPen(QColor("#F1F5F8"))
        painter.setFont(QFont("Segoe UI", 28, QFont.Black))
        painter.drawText(QRectF(0, 165, 560, 44), Qt.AlignCenter, "KRAI PLAYER")
        painter.setPen(QColor("#C7D2DC"))
        painter.setFont(QFont("Segoe UI", 11, QFont.DemiBold))
        painter.drawText(QRectF(0, 212, 560, 28), Qt.AlignCenter, "PREMIUM SILVER  •  WINDOWS x64")
        painter.end()
        super().__init__(pm)
        self.setWindowFlag(Qt.WindowStaysOnTopHint)

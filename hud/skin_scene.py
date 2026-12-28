"""Shared cached drawing surface and animation scheduler for Qt themes."""

import ctypes
import math
import os
import time

from PySide6.QtCore import QPointF as P, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion


def tint(ink, alpha):
    color = QColor(ink)
    color.setAlpha(round(alpha))
    return color


def motion_allowed():
    if os.name != 'nt':
        return True
    enabled = ctypes.c_int(1)
    # SPI_GETCLIENTAREAANIMATION
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


def remaining_arcs(percent, ticks):
    """From twelve towards nine: empty elapsed segments first, then the current fraction."""
    elapsed = ticks * (1 - min(100, max(0, percent or 0)) / 100)
    return [max(0, min(1, i + 1 - elapsed)) for i in range(ticks)]


class LayerScene:
    """One backing layer for this window, with small animated overlays on the existing timer."""

    def __init__(self):
        self.layer = None
        self.backdrop = None
        self.jobs = []
        self.region = QRegion()
        self.enabled = False
        self.moving = False
        self.generating = self.active_motion = False
        self.last = time.monotonic()
        self.previous = {}
        self.reset_at = {}

    def begin(self, options, snap, w, h, scale):
        self.jobs.clear()
        self.region = QRegion()
        self.scale = scale
        turn = snap['turn']
        self.enabled = options.get(self.motion_key, True) and motion_allowed()
        if not self.enabled:
            self.reset_at.clear()
        self.active_motion = self.enabled and bool(turn['active'])
        self.generating = bool(turn['active'] and not turn['first_wait'] and not turn['tool_active'])
        self.moving = self.enabled and self.generating
        self.speed = max(0, turn.get('speed_numeric') or 0)
        self.advance()
        for row in snap['quotas']:
            period = row['window_minutes']
            value = row['remaining_percent']
            if value is None or row.get('pending'):
                continue
            old = self.previous.get(period)
            # Follow actual snapshots only; elapsed wall time alone is not evidence of a refill.
            remaining = row['time_left_percent']
            if old and self.enabled:
                old_value, old_time = old
                new_period = (
                    remaining is not None
                    and old_time is not None
                    and remaining >= 99
                    and remaining > old_time + 1
                )
                if value > old_value and (value == 100 or new_period):
                    self.reset_at[period] = self.last
            self.previous[period] = (value, remaining)
        size = math.ceil(w * scale), math.ceil(h * scale)
        if self.layer is None or (self.layer.width(), self.layer.height()) != size:
            self.layer = QPixmap(*size)
        self.layer.setDevicePixelRatio(scale)
        self.layer.fill(Qt.transparent)

    def advance(self):
        self.last = time.monotonic()

    def add(self, rect, draw, until=math.inf):
        self.jobs.append((draw, until))
        s = self.scale
        self.region |= QRegion(
            QRectF(rect.x() * s, rect.y() * s, rect.width() * s, rect.height() * s).toAlignedRect()
        )

    def paint(self, p):
        p.drawPixmap(P(), self.layer)
        for draw, until in self.jobs:
            draw(p, min(self.last, until))

    def running(self):
        return self.enabled and any(end > self.last for _, end in self.jobs)

    def draw_backdrop(self, p, w, h, t, pill, compact, stops, shell):
        scale = p.deviceTransform().m11()
        key = (w, h, scale, pill, compact, stops)
        if pill or w * h * scale * scale > 1250000:
            self.backdrop = None
            shell(p, w, h, t, pill, compact, stops)
            return
        if self.backdrop is None or self.backdrop[0] != key:
            image = QPixmap(math.ceil(w * scale), math.ceil(h * scale))
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            with QPainter(image) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                shell(painter, w, h, t, pill, compact, stops)
            self.backdrop = key, image
        p.drawPixmap(P(), self.backdrop[1])

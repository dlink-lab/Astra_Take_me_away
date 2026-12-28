"""Ocean HUD artwork. Coordinates are logical pixels; the host owns all hit regions."""

import ctypes
from functools import lru_cache
import math
import os
import time

from PySide6.QtCore import Qt, QRectF, QPointF as P
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from skin_art import tint

TAU = math.tau
NAVY, BLUE, AQUA, CORAL = '#0d2a3f', '#07699e', '#3ea9d1', '#e86642'


def stroke(ink, width=1.4):
    return QPen(QColor(ink), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def poly(*pairs):
    return QPolygonF([P(x, y) for x, y in pairs])


def line(p, x, y, u, v):
    p.drawLine(P(x, y), P(u, v))


def disk(p, x, y, r, ink):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ink))
    p.drawEllipse(P(x, y), r, r)


def curve(p, x, y, *controls):
    path = QPainterPath(P(x, y))
    path.cubicTo(*controls)
    p.drawPath(path)


def bubble(p, x, y, radius, strength=1):
    p.setPen(stroke(tint('#288dbd', 126 * strength), 0.9))
    p.setBrush(tint('#c1f1ff', 145 * strength))
    p.drawEllipse(P(x, y), radius, radius)
    disk(p, x - radius * 0.29, y - radius * 0.35, max(0.5, radius * 0.32), tint('#ffffff', 245 * strength))


@lru_cache(maxsize=32)
def wave(width, height, wavelength):
    path = QPainterPath(P(0, 0))
    for i in range(math.ceil(width / wavelength)):
        x = i * wavelength
        path.cubicTo(
            x + wavelength * 0.24, -height * 3.45, x + wavelength * 0.76, height * 3.45, x + wavelength, 0
        )
    return path


def star(p, x, y, r, ink):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ink))
    p.drawPolygon(
        poly(
            *[
                (
                    x + math.sin(i * TAU / 10) * r * (0.48 if i % 2 else 1),
                    y - math.cos(i * TAU / 10) * r * (0.48 if i % 2 else 1),
                )
                for i in range(10)
            ]
        )
    )


def depth_stops(h, layout, compact):
    """Keep the shallows, reef and sand aligned with visible rows even when the panel is cropped."""
    if compact or layout is None:
        return 38, max(44, h * 0.74), h - 7
    bed = layout.cost_title.top - 2 if layout.cost_title.height else h - 10
    bed = max(42, min(bed, h - 10))
    reef = layout.quota_title.top - 10 if layout.quota_title.height else bed
    middle = next((section.top - 5 for section in (layout.trend, layout.context) if section.height), reef)
    reef = min(bed, max(40, reef))
    return min(reef, max(39, middle)), reef, bed


def below(p, width, bottom, crest, fill):
    shape = QPainterPath(crest)
    shape.lineTo(width + 128, bottom)
    shape.lineTo(-128, bottom)
    shape.closeSubpath()
    p.fillPath(shape, fill)


def fronds(p, x, y, size, ink, side):
    p.save()
    p.translate(x, y)
    p.scale(side * size, size)
    for dx, dy in ((-4, 19), (3, 31), (9, 16)):
        leaf = QPainterPath(P())
        leaf.cubicTo(dx - 5, -dy * 0.36, dx + 2, -dy * 0.64, dx, -dy)
        leaf.cubicTo(dx + 7, -dy * 0.72, dx - 1, -dy * 0.28, 1, 0)
        p.fillPath(leaf, QColor(ink))
    p.restore()


def reef_edge(p, w, y, depth):
    if depth < 28:
        return
    p.save()
    # Keep detailed plant silhouettes in the margins. The centre stays clear for the readings.
    for x, side in ((0, 1), (w, -1)):
        p.save()
        p.translate(x, y)
        p.scale(side, 1)
        p.setPen(Qt.NoPen)
        for dx, dy, rx, ry in ((0, -4, 48, 13), (6, -11, 13, 12), (1, -20, 10, 16), (56, 0, 42, 8)):
            p.setBrush(tint('#207fa3', 58))
            p.drawEllipse(P(dx, dy), rx, ry)
        fronds(p, 2, 0, min(1.55, depth / 58), '#409daf', 1)
        fronds(p, 8, -1, min(0.61, depth / 50), '#168c91', 1)
        p.restore()
    # Branching staghorn coral and a fan on the far edge of the sand.
    if depth > 76:
        p.translate(w - 6, y)
        p.scale(0.82, 0.91)
        p.setBrush(Qt.NoBrush)
        p.setPen(stroke('#ed8065', 2.6))
        curve(p, 0, 3, -1, -14, 5, -22, 0, -39)
        curve(p, 1, -12, -7, -17, -4, -19, -6, -23)
        curve(p, 1, -24, -6, -26, -3, -30, -6, -33)
        curve(p, 1, -16, 6, -19, 5, -26, 7, -29)
        p.setPen(stroke('#f7b175', 1.7))
        line(p, -4, -19, -8, -20)
        line(p, -4, -29, -2, -34)
    p.restore()


def seabed(p, w, h, y, t):
    sand = QPainterPath(P(-1, y - 4))
    sand.cubicTo(w * 0.18, y + 1, w * 0.28, y - 6, w * 0.52, y)
    sand.cubicTo(w * 0.71, y + 4, w * 0.87, y - 10, w + 1, y - 4)
    p.strokePath(sand, stroke('#fff8d3', 3))
    grad = QLinearGradient(0, y, 0, h)
    grad.setColorAt(0, QColor('#fff4d5'))
    grad.setColorAt(1, QColor(t['sand']))
    below(p, w, h + 1, sand, grad)
    # Wind ripples, small shells and two low dunes leave the cost columns untouched.
    if h - y >= 32:
        dune = wave(w, 2.2, 88).translated(0, h - 8)
        below(p, w, h + 1, dune, QColor('#eed09e'))
        p.strokePath(dune, stroke('#ffefc5', 1.2))
        star(p, 32, h - 8, 7.6, '#ee8054')
        disk(p, 32, h - 8, 1.5, '#ffce8d')
        icon(p, 'coin', P(w - 53, h - 7), 12, '#b47751')
        for x, dy in (
            (17, 4),
            (48, 8),
            (53, 6),
            (91, 8),
            (w - 29, 4),
            (w - 68, 8),
            (w - 74, 7),
            (w - 105, 4),
        ):
            disk(p, x, h - dy, 1.05, '#c59767')
    else:
        star(p, 22, h - 6, 5, CORAL)


def shell(p, w, h, t, pill, compact, stops):
    p.save()
    box = QRectF(0.65, 0.65, w - 1.3, h - 1.3)
    path = QPainterPath()
    radius = h / 2 if pill else 14
    path.addRoundedRect(box, radius, radius)
    p.setClipPath(path, Qt.IntersectClip)
    if pill:
        p.fillPath(path, QColor('#dff6ff'))
        p.setPen(stroke('#ffffff', 2))
        line(p, 15, 3, w * 0.57, 3)
    else:
        middle, reef, bed = stops
        sky = QLinearGradient(0, 0, 0, 39)
        sky.setColorAt(0, QColor('#95d8fc'))
        sky.setColorAt(1, QColor('#fff9df'))
        p.fillPath(path, sky)
        # Sky above a distinct horizon. Keep the sun away from the toolbar actions.
        if not compact and w > 300:
            disk(p, w * 0.495, 31, 17, tint('#fff5b7', 125))
            disk(p, w * 0.495, 31, 11, '#ffc65d')
            disk(p, w * 0.495, 29, 9.7, '#ffe991')
            p.setBrush(Qt.NoBrush)
            p.setPen(stroke(tint(NAVY, 170), 1.05))
            for x, y in ((w * 0.449, 16), (w * 0.557, 11)):
                curve(p, x - 4, y - 1, x - 2, y - 1, x - 1, y, x, y + 1.3)
                curve(p, x, y + 1.3, x + 1, y, x + 2, y - 1, x + 4, y - 1)
        for x, y in ((22, 11), (w - 58, 10), (w * 0.31, 9)):
            for dx, dy, r in ((-8, 0, 4), (-1, -2, 6), (6, 0, 3.6)):
                disk(p, x + dx, y + dy, r, tint('white', 115))
        # Continuous water column. The two screen-space tints keep the sides deeper.
        sea = QLinearGradient(0, 34, 0, max(42, bed))

        def depth(y):
            return min(0.99, max(0.01, (y - 34) / max(8, bed - 34)))

        sea.setColorAt(0, QColor('#77d9ed'))
        sea.setColorAt(depth(min(106, middle - 6)), QColor('#d5f7fc'))
        sea.setColorAt(depth(middle), QColor('#8eddea'))
        sea.setColorAt(depth(reef), QColor('#53b3d3'))
        if middle == bed:
            # A speed-only layout has no midwater cards to back the text.
            sea.setColorAt(0.99, QColor('#bcebf4'))
            sea.setColorAt(1, QColor('#abe5ee'))
        else:
            sea.setColorAt(1, QColor('#287da8'))
        crest = wave(w, 2.4, 60).translated(0, 36)
        below(p, w, h, crest, sea)
        p.strokePath(crest, stroke('#ffffff', 2.7))
        p.strokePath(crest.translated(0, 1.5), stroke('#369fc3', 1))
        p.strokePath(wave(w, 1.6, 39).translated(0, 40), stroke(tint('white', 153), 1))
        if not compact:
            p.save()
            p.setClipRect(QRectF(0, 40, w, max(0, bed - 40)), Qt.IntersectClip)
            light = QLinearGradient(0, 40, 0, min(bed, 315))
            light.setColorAt(0, tint('white', 142))
            light.setColorAt(0.45, tint('white', 89))
            light.setColorAt(1, tint('white', 0))
            for x, width, slant in (
                (0.06, 25, 94),
                (0.29, 8, 104),
                (0.44, 49, 111),
                (0.62, 15, 91),
                (0.76, 31, 90),
                (0.95, 9, 47),
            ):
                start = x * w
                beam = QPainterPath()
                beam.addPolygon(
                    poly(
                        (start, 39),
                        (start + width, 39),
                        (start + width - slant, 302),
                        (start - slant - 40, 302),
                    )
                )
                p.fillPath(beam, light)
            for i in range(3):
                p.strokePath(
                    wave(w + 50, 4, 79).translated(-10 * i, 44 + i * 5), stroke(tint('white', 95), 1.1)
                )
            p.restore()
            if bed - reef > 32:
                wash = QLinearGradient(0, 0, w, 0)
                for stop, opacity in ((0, 5), (0.05, 224), (0.25, 232), (0.75, 225), (0.95, 227), (1, 6)):
                    wash.setColorAt(stop, tint('#e1f7ff', opacity))
                below(p, w, bed + 4, wave(w, 1.8, 106).translated(0, reef - 2), wash)
                p.strokePath(wave(w, 1.8, 106).translated(0, reef - 2), stroke(tint('white', 180), 1))
            reef_edge(p, w, bed, bed - reef)
        seabed(p, w, h, bed, t)
    p.setPen(stroke(tint(BLUE, 105), 1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.restore()


def tile(p, box, t, fill, edge, slot):
    if fill.alpha() == t['tile_alpha']:
        # Light translucent panels reveal the rays above, deepening into the reef below.
        fill = QLinearGradient(0, box.top(), 0, box.bottom())
        a, b = t['water_cards'][slot]
        fill.setColorAt(0, tint(a, 204 if slot < 2 else 232))
        fill.setColorAt(1, tint(b, 177 if slot < 2 else 229))
    p.save()
    p.setBrush(fill)
    p.setPen(stroke(edge or tint('#569bb6', 74), 1))
    p.drawRoundedRect(box, 12, 12)
    p.setPen(stroke(tint('white', 178), 1))
    line(p, box.left() + 11, box.top() + 1, box.right() - 12, box.top() + 1)
    bubble(p, box.right() - 5, box.top() + 11, 2, 0.65)
    bubble(p, box.right() - 8, box.top() + 6, 1.35, 0.7)
    p.restore()


def chip(p, rect, ink, badge):
    p.save()
    p.translate(rect.topLeft())
    w, h = rect.width(), rect.height()
    if badge:
        path = QPainterPath(P(0, 4))
        for i in range(5):
            x = w * i / 5
            path.cubicTo(x + 1, -0.5, x + w / 5 - 1, -0.5, x + w / 5, 4)
        path.lineTo(w, h - 4)
        path.quadTo(w, h, w - 5, h)
        path.lineTo(5, h)
        path.quadTo(0, h, 0, h - 4)
        path.closeSubpath()
        p.fillPath(path, QColor(ink))
    else:
        path = QPainterPath(P(h * 0.6, 1))
        path.lineTo(w - h * 0.52, 0.5)
        path.cubicTo(w + 3, 0.5, w + 2, h - 1, w - h * 0.64, h - 1)
        path.lineTo(h * 0.54, h - 0.5)
        path.cubicTo(-3, h - 0.5, -1, 1, h * 0.6, 1)
        p.fillPath(path, tint(AQUA, 33))
        p.strokePath(path, stroke(tint(BLUE, 95), 1))
    p.restore()


def drop(p, center, size, color, label=''):
    p.save()
    p.translate(center)
    p.scale(size / 18, size / 18)
    path = QPainterPath(P(0, -9))
    path.cubicTo(-20, 14, 20, 14, 0, -9)
    p.fillPath(path, QColor(color))
    if label:
        f = QFont('Segoe UI')
        f.setPixelSize(10 if len(label) == 1 else 8)
        f.setWeight(QFont.Bold)
        p.setPen(Qt.white)
        p.setFont(f)
        p.drawText(QRectF(-9, -5, 18, 13), Qt.AlignCenter, label)
    p.restore()


def lifebuoy(p, center, size):
    p.save()
    p.translate(center)
    p.scale(size / 18, size / 18)
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke('#a2392c', 4.6))
    p.drawEllipse(P(), 6, 6)
    p.setPen(stroke('#fc785d', 3.6))
    p.drawEllipse(P(), 6, 6)
    for i in range(4):
        p.setPen(QPen(QColor('white'), 3.55, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(QRectF(-6, -6, 12, 12), (i * 90 + 24) * 16, 42 * 16)
    p.restore()


def icon(p, kind, center, size=18, ink=BLUE, phase=0):
    p.save()
    p.translate(center)
    p.scale(size / 20, size / 20)
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke(ink, 1.65))
    if kind in ('theme', 'coin'):
        path = QPainterPath(P(-3, 6))
        path.lineTo(-9, -2)
        for i in range(5):
            x = i * 3.6 - 9
            y = -3 - 4 * math.sin(math.pi * (i + 0.5) / 5)
            path.quadTo(x + 1.8, y - 4, x + 3.6, -2 - 4 * math.sin(math.pi * (i + 1) / 5))
        path.lineTo(3, 6)
        path.closeSubpath()
        p.fillPath(path, QColor('#bde8f7' if kind == 'theme' else '#ffd787'))
        p.drawPath(path)
        for x in (-5, 0, 5):
            line(p, 0, 5, x, -4)
        disk(p, 0, 4, 3.4, ink)
        disk(p, -0.25, 3.5, 2.25, 'white')
    elif kind == 'settings':
        p.drawEllipse(P(), 6.15, 6.15)
        for _ in range(8):
            line(p, 0, 0, 0, -9)
            p.rotate(45)
        disk(p, 0, 0, 2.5, ink)
        disk(p, 0, 0, 1, 'white')
    elif kind == 'collapse':
        for sign in (-1, 1):
            curve(p, -6, sign * 6, -0.5, sign * 3, 0.5, -sign * 3, 6, -sign * 6)
            p.setBrush(QColor(ink))
            p.drawEllipse(P(5, -sign * 4.8), 1.9, 0.85)
            p.setBrush(Qt.NoBrush)
    elif kind == 'anchor':
        p.drawEllipse(P(0, -6), 2, 2)
        line(p, 0, -4, 0, 8)
        line(p, -4, -2, 4, -2)
        curve(p, -8, 2, -5, 10, 5, 10, 8, 2)
        for sign in (-1, 1):
            line(p, 8 * sign, 2, 4 * sign, 3)
    elif kind == 'bottle':
        p.rotate(24 + 9 * math.sin(phase * 3))
        p.setBrush(QColor('#c2f1ff'))
        p.drawRoundedRect(QRectF(-5, -4, 10, 13), 3, 3)
        p.drawRect(QRectF(-2, -8, 4, 4))
        p.fillRect(QRectF(-2.5, -10, 5, 2), QColor(CORAL))
        p.fillRect(QRectF(-3, -1, 6, 7), QColor('#fff6ce'))
        line(p, 0, -1, 0, 4)
        line(p, -2, 2, 0, 4)
        line(p, 2, 2, 0, 4)
    elif kind == 'hook':
        line(p, 0, -7, 0, 2)
        curve(p, 0, 2, 0, 8, 8, 8, 7, 1)
        line(p, 7, 1, 5, 3)
    elif kind == 'crest':
        curve(p, -9, 3, -4, 4, -3, -6, 3, -5)
        curve(p, 3, -5, 8, -4, 4, 1, 2, -1)
        curve(p, 0, 0, 3, 4, 6, 4, 9, 2)
    elif kind == 'crab':
        for sign in (-1, 1):
            for k in range(2):
                line(p, sign * 3, 2 + k * 2, sign * (8 - k), 4 + k * 2)
            line(p, sign * 4, 1, sign * 7, -3)
            p.save()
            p.translate(sign * 7, -4)
            p.rotate(sign * 15 * math.sin(TAU * phase))
            angle = 40 + sign * 25 * math.sin(TAU * phase)
            p.setBrush(QColor(ink))
            p.drawPie(QRectF(-2.4, -2.5, 4.8, 5), int(16 * (90 + angle)), int(16 * (360 - 2 * angle)))
            p.restore()
        p.setBrush(QColor(ink))
        p.drawEllipse(P(0, 2), 4.7, 3.3)
        for x in (-2, 2):
            disk(p, x, -1, 1.65, ink)
            disk(p, x, -1, 0.85, 'white')
    p.restore()


def anchor_icon():
    img = QPixmap(36, 36)
    img.setDevicePixelRatio(2)
    img.fill(Qt.transparent)
    with QPainter(img) as p:
        p.setRenderHint(QPainter.Antialiasing)
        icon(p, 'anchor', P(9, 9), 17)
    return QIcon(img)


def minnow(p, x, y, size, ink, angle=0):
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    p.scale(size / 12, size / 12)
    p.setBrush(QColor(ink))
    p.setPen(Qt.NoPen)
    p.drawPolygon(poly((-2, 0), (-6, -3), (-6, 3)))
    p.drawEllipse(P(1, 0), 4.7, 2.8)
    disk(p, 3, -0.6, 0.8, 'white')
    p.restore()


# Each creature has its own 24 × 36 silhouette. The navy contour keeps the
# numeral readable at 1x. Details inside the silhouette simplify on the small card.
SEALIFE_GLYPHS = {
    '0': 'puffer',
    '1': 'seahorse',
    '2': 'eel',
    '3': 'crab',
    '4': 'sailboat',
    '5': 'clownfish',
    '6': 'nautilus',
    '7': 'shark',
    '8': 'octopus',
    '9': 'whale',
    '.': 'pearl',
    '~': 'crest',
}


def advance(ch):
    return 0.36 if ch == '.' else 1.0


def eye(p, x, y, closed=False, radius=3.05):
    if closed:
        p.setPen(stroke(NAVY, 1.7))
        p.setBrush(Qt.NoBrush)
        curve(p, x - radius * 0.68, y, x - 1, y + 2, x + 1, y + 2, x + radius * 0.68, y)
        return
    disk(p, x, y, radius + 0.68, NAVY)
    disk(p, x, y, radius, 'white')
    disk(p, x - 0.45, y + 0.3, radius * 0.7, NAVY)
    disk(p, x - 0.95, y - 0.48, radius * 0.24, 'white')


def body(p, path, color, width=6):
    p.strokePath(path, stroke(NAVY, width + 3.5))
    p.strokePath(path, stroke(color, width))


def fin(p, color, *vertices):
    p.setPen(QPen(QColor(NAVY), 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QColor(color))
    p.drawPolygon(poly(*vertices))


def ring(p, box, color, width):
    path = QPainterPath()
    path.addEllipse(QRectF(*box))
    body(p, path, color, width)


def cheek(p, x, y):
    p.setPen(stroke('#ff886c', 1.65))
    line(p, x - 1, y, x + 1, y)


def creature(p, ch, detail, closed):
    animal = SEALIFE_GLYPHS[ch]
    gold = '#ffb832'
    orange = '#ff7b35'
    teal = '#10b9ad'
    pink = '#f56894'
    azure = '#37a3ed'
    if animal == 'puffer':
        fin(p, orange, (6, 19), (1, 13), (1, 24))
        fin(p, orange, (17, 22), (22, 16), (23, 26))
        for x, y, dx, dy in [
            (6, 8, -3, -4),
            (11, 6, -1, -5),
            (16, 7, 2, -5),
            (6, 26, -4, 3),
            (15, 29, 2, 5),
            (9, 29, -2, 5),
        ]:
            fin(p, gold, (x - 2, y), (x + dx, y + dy), (x + 2, y))
        ring(p, (5.8, 6.5, 12.5, 22.7), gold, 6.4)
        eye(p, 16.7, 9, closed)
        disk(p, 21.6, 13.5, 1.9, CORAL)
        for x, y in ((6, 14), (8, 10), (9, 27), (17, 24)):
            disk(p, x, y, 1.05, '#ae5026')
    elif animal == 'seahorse':
        fin(p, orange, (9, 7), (9, 1), (13, 4), (17, 1), (17, 6), (21, 7), (17, 11))
        fin(p, '#ff8367', (14, 13), (22, 14), (19, 17), (21, 21), (15, 20))
        path = QPainterPath(P(4, 12))
        path.lineTo(12.5, 6)
        path.cubicTo(15, 5, 14, 11, 13, 16)
        path.lineTo(12, 25)
        path.cubicTo(13, 33, 22, 31, 18, 26)
        body(p, path, gold, 6)
        p.setPen(stroke(NAVY, 3.7))
        line(p, 5, 11, 2.3, 11)
        p.setPen(stroke(orange, 1.5))
        line(p, 5, 11, 2.3, 11)
        eye(p, 11, 7, closed)
        cheek(p, 10, 12)
        if detail:
            p.setPen(stroke('#bd5b25', 1.25))
            for y in (16, 19, 22):
                line(p, 10.3, y, 12.5, y + 0.5)
        p.setPen(stroke(NAVY, 1.4))
        p.setBrush(Qt.NoBrush)
        curve(p, 19, 25, 16, 22, 14, 27, 17, 27)
        p.setPen(stroke(NAVY, 3.4))
        line(p, 6, 31, 15, 31)
    elif animal == 'eel':
        fin(p, '#5ae4cc', (7, 7), (5, 1), (10, 4), (14, 1), (16, 6))
        fin(p, '#31d7c5', (15, 30), (22, 24), (21, 30), (23, 34), (15, 33))
        path = QPainterPath(P(5.5, 11))
        path.cubicTo(10, -2, 27, 9, 14, 19)
        path.quadTo(8, 23, 5, 29.8)
        path.lineTo(16, 29.8)
        body(p, path, teal, 6.1)
        disk(p, 6.4, 10.4, 5, NAVY)
        disk(p, 6.4, 10.4, 3.7, '#59e3bc')
        eye(p, 6.2, 8.4, closed)
        p.setPen(stroke(NAVY, 1.3))
        line(p, 2.5, 12, 5.5, 12.5)
        if detail:
            for x, y in [(15, 8), (17.5, 12), (14, 17), (10, 21), (7, 25)]:
                disk(p, x, y, 1.05, '#cdfd98')
    elif animal == 'crab':
        for y in (9, 14, 22, 27):
            fin(p, orange, (18, y - 1), (23, y - 2), (22, y + 2), (18, y + 2))
        path = QPainterPath(P(7, 8))
        path.cubicTo(23, 1, 22, 17, 10, 17.6)
        path.cubicTo(24, 16.3, 21, 35, 6, 29.4)
        body(p, path, '#ff6448', 6.2)
        for y in (8, 28.8):
            p.setPen(stroke(NAVY, 1.45))
            p.setBrush(QColor('#ff754c'))
            p.drawPie(QRectF(0.9, y - 4.8, 9.6, 9.6), 180 * 16, 284 * 16)
        eye(p, 10.5, 4.3, closed, 2.45)
        eye(p, 16.6, 4.35, closed, 2.45)
        if detail:
            p.setPen(stroke('white', 1))
            p.setBrush(Qt.NoBrush)
            curve(p, 12, 9, 13, 10.5, 15, 10.5, 16, 9)
            disk(p, 17.5, 24, 1.2, '#ffcc8c')
    elif animal == 'sailboat':
        fin(p, '#ef5942', (15, 1.5), (5, 2.5), (15, 6))
        fin(p, '#4dcced', (14, 6), (2.1, 21.2), (14, 21.2))
        if detail:
            p.setPen(stroke('white', 1.65))
            line(p, 7, 17, 13, 17)
            line(p, 10, 13, 13, 13)
        p.setPen(stroke(NAVY, 3.2))
        line(p, 2.5, 21, 14, 6)
        line(p, 2.5, 21.4, 21.5, 21.4)
        p.setPen(stroke(NAVY, 4.5))
        line(p, 15.5, 3, 15.5, 32.4)
        fin(p, orange, (3, 28), (22.5, 28), (19.5, 32.2), (9, 32.2))
        if detail:
            for x in (10, 14, 18):
                disk(p, x, 30, 0.84, '#fffaf0')
    elif animal == 'clownfish':
        fin(p, orange, (9, 6), (12, 1), (15, 5))
        fin(p, orange, (16, 6), (22.6, 1.5), (21.8, 6), (23, 11))
        path = QPainterPath(P(16, 6))
        path.lineTo(6.5, 6)
        path.lineTo(5, 16.7)
        path.cubicTo(24, 9.7, 21, 36, 5.2, 28.3)
        body(p, path, '#ff812c', 6.5)
        if detail:
            for x, y, a, b in [(12, 3, 11, 9), (3, 11, 8.5, 12), (12, 26.6, 13.4, 32)]:
                p.setPen(stroke(NAVY, 3.6))
                line(p, x, y, a, b)
                p.setPen(stroke('white', 2.1))
                line(p, x, y, a, b)
        eye(p, 17, 21, closed, 3.15)
        cheek(p, 18, 25)
        fin(p, '#ff9943', (15, 27), (17, 31), (20, 28))
    elif animal == 'nautilus':
        for dx in (-1, 2, 5):
            p.setPen(stroke('#c55540', 1.35))
            p.setBrush(Qt.NoBrush)
            curve(p, 15, 6, 19 + dx, 7, 16 + dx, 3, 18 + dx, 1.5)
        path = QPainterPath(P(15, 6.5))
        path.quadTo(4.5, 9, 5.6, 24)
        body(p, path, '#ff9669', 5.8)
        ring(p, (5, 15.4, 14.1, 14.6), '#ffbb6a', 5.35)
        p.setPen(stroke('#984228', 1.3))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(
            poly(
                *[
                    (12 + 0.108 * i * math.cos(i * 0.34), 22.6 + 0.108 * i * math.sin(i * 0.34))
                    for i in range(53)
                ]
            )
        )
        eye(p, 13, 6.9, closed)
        cheek(p, 16, 10)
    elif animal == 'shark':
        fin(p, azure, (8, 6), (11.8, 1), (15.5, 6))
        fin(p, azure, (10, 18), (19, 15), (15, 22))
        fin(p, azure, (9, 28), (13, 34), (8, 32), (2, 34), (5, 28))
        path = QPainterPath(P(5.2, 7.6))
        path.lineTo(18.6, 7.6)
        path.quadTo(10, 19, 7.8, 28)
        body(p, path, '#4388d2', 6.3)
        eye(p, 6.1, 6.2, closed, 2.85)
        fin(p, 'white', (2, 10), (11, 10), (9, 13.5), (7, 11.4), (5, 13.5))
        if detail:
            p.setPen(stroke(NAVY, 1.05))
            for x in (12, 14, 16):
                line(p, x, 6, x - 1, 9)
    elif animal == 'octopus':
        p.setPen(stroke(NAVY, 3.2))
        p.setBrush(Qt.NoBrush)
        for x in (5, 10, 15, 20):
            curve(p, x, 26, x - 3, 31, x + 3, 33, x, 34)
        ring(p, (5.4, 16, 13.2, 12.5), pink, 5.5)
        ring(p, (5.8, 5.4, 12.4, 11.7), '#f486b4', 5.4)
        eye(p, 5.65, 9, closed, 2.55)
        eye(p, 18.45, 9, closed, 2.55)
        disk(p, 12, 14.9, 1.7, NAVY)
        disk(p, 12, 14.9, 0.78, '#ffbada')
        if detail:
            for x in (5, 10, 15, 20):
                p.setPen(stroke(pink, 1.25))
                curve(p, x, 27, x - 3, 31, x + 3, 33, x, 34)
    elif animal == 'whale':
        p.setPen(stroke('#078fba', 1.6))
        p.setBrush(Qt.NoBrush)
        for x in (6, 15):
            curve(p, 11, 6, 11, 1, x, 0, x, 2.8)
        path = QPainterPath(P(18.2, 12))
        path.quadTo(21, 26, 9.5, 30)
        body(p, path, azure, 5.8)
        fin(p, azure, (11, 29), (3, 26), (5.5, 31), (2, 34), (10, 33))
        ring(p, (5, 7.5, 13, 12.6), '#489adf', 6)
        eye(p, 5.6, 13, closed)
        cheek(p, 6.1, 17.7)
        fin(p, '#74dbef', (14, 18), (11, 24), (17, 22))


@lru_cache(maxsize=72)
def sprite(ch, height, detail, closed):
    # Only the small, transparent character sprites are cached. No full-frame image assets.
    image = QImage(round(height * 2 / 3), height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(height / 36, 0)
        p.scale(height / 36 * 11 / 12, height / 36)
        creature(p, ch, detail, closed)
    return image


def draw_number(p, rect, text, ink, right=False, scene=None):
    units = sum(advance(ch) for ch in text)
    pitch = min(rect.height() * 2 / 3, rect.width() / max(units, 4.36))
    h = pitch * 1.5
    left = rect.right() - pitch * units if right else rect.left()
    top = rect.center().y() - h / 2
    res = max(24, round(h * p.deviceTransform().m11() * 1.5))
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for i, ch in enumerate(text):
        box = QRectF(left, top, pitch, h)
        if ch == '.':
            x = left + 0.18 * pitch
            y = top + h - 0.18 * pitch
            disk(p, x, y, 0.155 * pitch, BLUE)
            disk(p, x - 0.04 * pitch, y - 0.05 * pitch, 0.06 * pitch, 'white')
        elif ch.isascii() and ch.isdigit():

            def paint(painter, now, b=box, c=ch, index=i):
                closed = now > 0 and (now - index * 0.33) % 4 < 0.14
                painter.save()
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawImage(b, sprite(c, res, h >= 30, closed))
                painter.restore()

            if scene and scene.moving and ch != '4':
                scene.add(box.adjusted(-1, -1, 1, 1), paint)
            else:
                paint(p, 0)
        else:
            p.setPen(stroke(ink, pitch * 0.15))
            line(p, left + pitch * 0.24, rect.center().y(), left + pitch * 0.76, rect.center().y())
        left += pitch * advance(ch)
    p.restore()


def angler(p, center, state, color, phase=None):
    p.save()
    p.translate(center)
    p.setPen(stroke(NAVY, 1.25))
    p.setBrush(QColor('#68cadc'))
    tail = 1.7 * math.sin(TAU * phase) if phase is not None else 0
    p.drawPolygon(poly((6, 3), (13, -1 + tail), (12, 4 + tail), (13, 8 + tail)))
    p.drawEllipse(P(-0.5, 4), 9.4, 7.8)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#fff3cc'))
    p.drawEllipse(P(-1, 8), 5.3, 2.7)
    p.setPen(stroke(NAVY, 1.25))
    p.setBrush(Qt.NoBrush)
    curve(p, 2, -2, 4, -11, -5, -16, -9, -10)
    if state in ('mismatch', 'likely_mismatch'):
        line(p, -7, -2, -2, 0)
        p.setBrush(QColor(NAVY))
        p.drawEllipse(P(-6, 7), 3.2, 2.5)
        for i in range(3):
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.white)
            p.drawPolygon(poly((-9 + i * 2, 5), (-8 + i * 2, 7), (-7 + i * 2, 5)))
    elif state == 'idle':
        curve(p, -7, 1, -6, 3, -4, 3, -3, 1)
        p.drawPolyline(poly((4, 1), (7, 1), (4, 4), (7, 4)))
    else:
        curve(p, -9, 6, -8, 8, -5, 9, -3, 6)
    if state in ('uncertain', 'retry'):
        p.setBrush(Qt.NoBrush)
        curve(p, -7, 0, -7, -3, -1, 0, -5, 2)
        disk(p, -5, 3, 0.7, NAVY)
    elif state != 'idle':
        disk(p, -5, 2, 2.6, 'white')
        disk(p, -5.4, 2, 1.5, NAVY)
    lamp = QColor(color)
    if phase is not None:
        lamp.setAlphaF(0.72 + 0.27 * math.sin(TAU * phase / 1.6))
    lit = state != 'idle' or phase is not None
    if lit:
        disk(p, -9, -9, 5.9, tint(lamp, 48))
    p.setBrush(lamp if lit else QColor('#eefaff'))
    p.setPen(stroke(lamp, 1.2))
    p.drawEllipse(P(-9, -9), 3.4, 3.4)
    disk(p, -10, -10, 1, 'white')
    p.restore()


def aquarium(p, rect, used, color):
    p.save()
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke(tint(BLUE, 130), 1))
    p.drawRoundedRect(rect, 4, 4)
    p.fillRect(QRectF(rect.right() - 7, rect.top() - 1, 4, 5), QColor(BLUE))
    width = rect.width() * min(1, used)
    x = rect.left() + width
    if width > 0:
        p.save()
        p.setClipRect(QRectF(rect.left(), rect.top(), width, rect.height()), Qt.IntersectClip)
        p.strokePath(wave(rect.width(), 0.9, 17).translated(rect.left(), rect.top() + 3), stroke(color, 1))
        if width >= 12:
            minnow(p, x - 7, rect.center().y() + 1.6, 9, '#ffffff')
        if used >= 0.95:
            for dx, dy in ((13, 4), (16, 7), (19, 4)):
                disk(p, x - dx, rect.top() + dy, 1.1, 'white')
        p.restore()
    if rect.width() - width > 22:
        bubble(p, rect.right() - 14, rect.top() + 8, 2)
        bubble(p, rect.right() - 20, rect.top() + 5, 1.3)
    p.restore()


@lru_cache(maxsize=16)
def water_light(points):
    # Decorations stay below the data line, never shift a reading or bridge missing rounds.
    ripple = QPainterPath(P(points[0][0], points[0][1] + 2))
    for (x, y), (u, v) in zip(points, points[1:]):
        count = max(2, math.ceil((u - x) / 2))
        for i in range(1, count + 1):
            f = i / count
            a = x + (u - x) * (f + 0.5 * f * (1 - f) * (1 - 2 * f))
            b = y + (v - y) * f * f * (3 - 2 * f)
            ripple.lineTo(a, b + 2.5 + 1.4 * math.sin(TAU * a / 14))
    return ripple


def wave_chart(p, runs, top, bottom, ink, t, selected, hovering, latest):
    # Water ripples are decoration. Keep anchors and missing intervals identical to telemetry.
    peak = min((dot for run in runs for _, dot in run), key=lambda d: d.y(), default=None)
    for run in runs:
        path = QPainterPath(run[0][1])
        for (_, a), (_, b) in zip(run, run[1:]):
            mid = (a.x() + b.x()) / 2
            path.cubicTo(mid, a.y(), mid, b.y(), b.x(), b.y())
        area = QPainterPath(path)
        area.lineTo(run[-1][1].x(), bottom)
        area.lineTo(run[0][1].x(), bottom)
        area.closeSubpath()
        grad = QLinearGradient(0, top, 0, bottom)
        grad.setColorAt(0, tint(AQUA, 140))
        grad.setColorAt(1, tint('#3dc8da', 24))
        p.fillPath(area, grad)
        p.save()
        p.setClipPath(area, Qt.IntersectClip)
        for dy in (5, 11):
            p.strokePath(path.translated(0, dy), stroke(tint('white', 165), 1.3))
        p.restore()
        p.strokePath(path, stroke(ink, 2))
        if len(run) > 1:
            ripple = water_light(tuple((dot.x(), dot.y()) for _, dot in run))
            p.strokePath(ripple, stroke(tint('white', 178), 1.15))
        for index, dot in run:
            if len(run) == 1:
                disk(p, dot.x(), dot.y(), 2.4, ink)
            if index == selected and hovering:
                icon(p, 'hook', dot + P(-2, -5), 11, NAVY)
                disk(p, dot.x(), dot.y(), 3.4, CORAL)
                disk(p, dot.x(), dot.y(), 1.7, 'white')
            elif dot == peak and index != latest:
                icon(p, 'crest', dot + P(0, -4), 9, BLUE)
    if not runs or runs[-1][-1][0] != latest:
        return None
    dot = runs[-1][-1][1]
    delta = runs[-1][-2][1].y() - dot.y() if len(runs[-1]) > 1 else 0
    p.save()
    p.translate(dot)
    p.rotate(max(-17, min(17, -delta)))
    p.setPen(stroke(CORAL, 2.6))
    line(p, -8, -1, 6, -1)
    p.setPen(stroke(NAVY, 1.45))
    lean = 2 if delta >= 0 else -2
    p.drawPolyline(poly((-5, -2), (-1, -5), (4, -2)))
    line(p, -1, -5, lean, -10)
    line(p, lean - 5, -9, lean + 4, -8)
    disk(p, lean, -12, 2.1, '#e67830')
    if dot == peak:
        icon(p, 'crest', P(7, -5), 7, BLUE)
    p.restore()
    return dot, delta


def shark(p, center, phase, depth):
    p.save()
    p.translate(center + P(1.6 * math.sin(phase * 3), depth * 9))
    path = QPainterPath(P(-6, 0))
    path.quadTo(-3, -2, -5, -9)
    path.quadTo(3, -7, 5, 0)
    p.fillPath(path, tint(NAVY, 190 * (1 - depth)))
    p.setPen(stroke(tint('white', 230 * (1 - depth)), 1))
    line(p, -11, 0, -4, 0)
    line(p, -9, 2, 1, 2)
    p.restore()


def tide_fractions(percent, count):
    """Elapsed time empties the leading arc clockwise from twelve o'clock."""
    elapsed = count * (1 - min(100, max(0, percent or 0)) / 100)
    return [max(0, min(1, i + 1 - elapsed)) for i in range(count)]


def tide(p, box, percent, text, t, count, rise=1):
    p.save()
    p.translate(box.center())
    radius = box.width() / 2 - 1
    inner = radius - 2.2
    face = QPainterPath()
    face.addEllipse(P(), inner, inner)
    p.fillPath(face, QColor('#f8feff'))
    if percent is not None:
        p.save()
        p.setClipPath(face, Qt.IntersectClip)
        fraction = min(1, max(0, percent / 100)) * rise
        # The two endpoints must be completely dry/full, regardless of the wave phase.
        height = inner * (1 - 2 * fraction)
        amplitude = min(0.9, inner - abs(height))
        level = wave(2 * inner, amplitude, 15).translated(-inner, height)
        water = QPainterPath(level)
        water.lineTo(inner + 16, inner + 1)
        water.lineTo(-inner, inner + 1)
        p.fillPath(water, QColor(t['tide_water']))
        if 0 < fraction < 1:
            p.strokePath(level, stroke(tint('#2188ae', 115), .85))
        p.restore()
    # Fixed gap in degrees per section. Clip the flat-ended fill rather than rounding it.
    bounds = QRectF(-radius, -radius, 2 * radius, 2 * radius)
    step = 360 / count
    sweep = step - math.degrees(2 / radius)
    base = QPen(QColor('#a1c5d5'), 2.6, Qt.SolidLine, Qt.FlatCap)
    active = QPen(QColor(t['tide_ring']), 2.8, Qt.SolidLine, Qt.FlatCap)
    for i, amount in enumerate(tide_fractions(percent, count)):
        start = 90 - i * step - (step - sweep) / 2
        p.setPen(base)
        p.drawArc(bounds, round(16 * start), -round(16 * sweep))
        if amount:
            fill = amount * min(1, max(0, count * rise - i))
            if fill > 0:
                p.setPen(active)
                p.drawArc(bounds, round(16 * (start - (1 - amount) * sweep)), -round(16 * sweep * fill))
    # The moon is an external index mark. Its position never displaces the label.
    disk(p, 0, -radius - 1, 4.45, NAVY)
    disk(p, -0.4, -radius - 0.8, 3.05, '#ffdf8d')
    disk(p, 0.9, -radius - 1.8, 2.8, NAVY)
    font = QFont('Segoe UI')
    font.setWeight(QFont.DemiBold)
    font.setPixelSize(11 if len(text) > 5 else 12)
    width = QFontMetricsF(font).horizontalAdvance(text)
    if width > 2 * inner - 3:
        font.setStretch(max(65, int(100 * (2 * inner - 3) / width)))
    p.setFont(font)
    p.setPen(QColor(NAVY if percent is not None else t['muted']))
    p.drawText(QRectF(-18, -9, 36, 18), Qt.AlignCenter, text)
    p.restore()


def channel(p, x, y, width, remaining, ink, segments, t):
    p.save()
    rect = QRectF(x, y, width, 7)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(t['track']))
    p.drawRoundedRect(rect, 3.5, 3.5)
    if remaining:
        p.setBrush(QColor(ink))
        p.drawRoundedRect(QRectF(x, y, width * min(1, remaining / 100), 7), 3.5, 3.5)
    for i in range(1, segments):
        at = x + i * width / segments
        p.setPen(stroke('white', 1.35))
        line(p, at, y, at, y + 6.5)
        disk(p, at, y + 0.5, 2, 'white')
        disk(p, at, y + 0.5, 1.35, CORAL)
    p.restore()


def salted_fish(p, center, pose, phase=None, flip=1, scale=1):
    p.save()
    p.translate(center)
    p.scale(scale, scale)
    p.rotate(flip * 360)
    if pose == 'critical':
        p.rotate(-15)
        drop(p, P(3, -7), 5, BLUE)
    if pose == 'abundant':
        p.rotate(9)
        p.setPen(stroke(BLUE, 1))
        for i in (-1, 0, 1):
            line(p, 12, i * 2, 15 + (i == 0) * 2, i * 2)
    if pose == 'severe':
        for x in (-4, 3):
            star(p, x, -6, 2.4, '#c67c0a')
        p.scale(1, -1)
    if pose == 'normal':
        bubble(p, -6, -6.5, 1.8)
    p.save()
    p.translate(4, 0)
    p.rotate(
        (-19 if pose == 'surplus' else 0) + (12 * math.sin(phase * TAU / 0.6) if phase is not None else 0)
    )
    p.setPen(stroke(NAVY, 1))
    p.setBrush(QColor('#f59a57'))
    p.drawPolygon(poly((-2, 0), (5, -3.6), (4, 0.2), (5, 3.5)))
    p.restore()
    p.setPen(stroke(NAVY, 1))
    p.setBrush(QColor('#fff5d4'))
    p.drawEllipse(P(-2, 0), 6.7, 4.3)
    p.setBrush(QColor('#7ec8d7'))
    p.setPen(Qt.NoPen)
    p.drawChord(QRectF(-8, -4, 12, 8), 0, 180 * 16)
    p.setPen(stroke(NAVY, 0.95))
    for x in (0, 2):
        line(p, x, -2, x - 1, 1)
    if pose in ('normal', 'severe'):
        line(p, -6, -1.4, -4, 1)
        line(p, -6, 1, -4, -1.4)
    else:
        disk(p, -5, -0.5, 1.2, NAVY)
    p.restore()


def motion_allowed():
    if os.name != 'nt':
        return True
    enabled = ctypes.c_int(1)
    # SPI_GETCLIENTAREAANIMATION
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


def bubbles(p, w, h, distance, sway):
    p.save()
    for side in (0, 1):
        for i in range(3):
            height = max(1, h - 53)
            r = (2, 3.4, 2.7)[i]
            travel = (distance + (i + 0.24 + side * 0.34) * height / 3) % height
            x = 8 + 2 * math.sin(travel * 0.04 + i) + sway
            fade = min(1, (height - travel) / 4, travel / 4)
            bubble(p, w - x if side else x, h - 14 - travel, r * (1.4 - 0.4 * fade), fade)
    p.restore()


def waiting(p, rect, ink, phase):
    p.save()
    size = rect.height()
    for i in range(3):
        f = (i / 3 + phase * 0.67) % 1
        x = rect.center().x() + size * 0.17 * math.sin(2 * TAU * f)
        bubble(
            p, x, rect.bottom() - size * (0.18 + 0.64 * f), size * 0.12, (0.65 + 0.35 * math.sin(math.pi * f))
        )
        disk(p, x, rect.bottom() - size * (0.18 + 0.64 * f), size * 0.055, ink)
    p.restore()


class Scene:
    """One backing layer for this window, with small animated overlays on the existing timer."""

    def __init__(self):
        self.layer = None
        self.backdrop = None
        self.jobs = []
        self.region = QRegion()
        self.enabled = False
        self.moving = False
        self.generating = False
        self.distance = 0
        self.last = time.monotonic()
        self.previous = {}
        self.reset_at = {}
        self.fin = None
        self.sink = None

    def begin(self, options, snap, w, h, scale):
        self.jobs.clear()
        self.region = QRegion()
        self.scale = scale
        turn = snap['turn']
        self.enabled = options.get('ocean_motion', True) and motion_allowed()
        if not self.enabled:
            self.reset_at.clear()
            self.fin = None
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
        now = time.monotonic()
        if self.moving:
            self.distance += min(0.15, now - self.last) * min(40, 9 + max(10, self.speed) * 0.31)
        self.last = now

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

    def scenery(self, p, w, h, t, pill, compact, layout):
        stops = depth_stops(h, layout, compact)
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

    def margins(self, p, w, h, tool):
        if self.enabled and (self.generating or tool):
            self.add(
                QRectF(0, 32, 15, h - 34),
                lambda painter, now: bubbles(painter, w, h, self.distance, math.sin(now * 3) if tool else 0),
            )
            self.region |= QRegion(
                QRectF(
                    (w - 15) * self.scale, 32 * self.scale, 15 * self.scale, (h - 34) * self.scale
                ).toAlignedRect()
            )
        else:
            bubbles(p, w, h, 0, 0)

    def track_fin(self, p, result):
        if not self.enabled or not result:
            self.fin = None
            return
        if result[1] > 0 and self.moving:
            dot, delta = result
            self.fin = dot - P(30 - min(18, self.speed * 0.19), -min(5, delta * 0.55))
            self.sink = None
        elif self.fin is not None:
            if self.sink is None:
                self.sink = self.last
            if self.last - self.sink >= 0.3:
                self.fin = None
        if self.fin is not None:
            pos = self.fin
            self.add(
                QRectF(pos.x() - 16, pos.y() - 11, 27, 24),
                lambda painter, now: shark(painter, pos, now, (now - self.sink) / 0.3 if self.sink else 0),
                self.sink + 0.3 if self.sink else math.inf,
            )

    def meter(self, p, box, t, row, count, fish):
        start = self.reset_at.get(row['window_minutes'], -math.inf)
        reset = self.enabled and self.last - start < 0.5

        def clock(painter, now):
            tide(
                painter,
                box,
                row['time_left_percent'],
                row['clock_text'],
                t,
                count,
                min(1, (now - start) / 0.4) if reset else 1,
            )

        if reset:
            self.add(box.adjusted(-4, -4, 4, 4), clock, start + 0.5)
        else:
            clock(p, self.last)
        if fish is None:
            return

        def swim(painter, now):
            salted_fish(
                painter,
                fish,
                row['alert_level'],
                now if self.moving else None,
                min(1, (now - start) / 0.5) if reset else 1,
            )

        if self.moving or reset:
            self.add(
                QRectF(fish.x() - 19, fish.y() - 19, 39, 39), swim, math.inf if self.moving else start + 0.5
            )
        else:
            swim(p, self.last)

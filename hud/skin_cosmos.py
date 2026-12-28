"""Deep Cosmos — star atlas artwork in Qt logical coordinates."""

from functools import lru_cache
from math import atan2, cos, degrees, hypot, pi, radians, sin, tau
from random import Random
import math

from PySide6.QtCore import QPointF as P, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from skin_scene import LayerScene, tint

ROW_HEIGHT = 82
COST_INSET = 4
SILVER = '#cfe2ff'
ICE = '#66c4ff'
GOLD = '#f5d47a'
SKY = '#070b15'


def stroke(color, width=1.35):
    return QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def line(p, x, y, u, v):
    p.drawLine(P(x, y), P(u, v))


def disk(p, point, radius, ink):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ink))
    p.drawEllipse(point, radius, radius)


@lru_cache(maxsize=32)
def star_path(r):
    path = QPainterPath()
    path.moveTo(0, -r)
    for i in range(1, 8):
        d = r if i % 2 == 0 else r * 0.26
        path.lineTo(d * sin(pi * i / 4), -d * cos(pi * i / 4))
    path.closeSubpath()
    return path


def star(p, point, r, ink):
    p.fillPath(star_path(r).translated(point), QColor(ink))


def glow(p, point, r, ink, alpha):
    g = QRadialGradient(point, r)
    g.setColorAt(0, tint(ink, alpha))
    g.setColorAt(1, tint(ink, 0))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawEllipse(point, r, r)


def chip(p, rect, ink, *, badge=False, radius=6):
    p.save()
    if badge:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ink))
    else:
        p.setPen(stroke(tint(ink, 95), 1))
        p.setBrush(tint(ink, 22))
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    p.restore()


def tile(p, box, t, fill, edge):
    p.setBrush(fill)
    p.setPen(stroke(edge or tint(t['border'], 46), 1))
    p.drawRoundedRect(box, 10, 10)
    for pt in (box.topRight() + P(-4, 4), box.bottomLeft() + P(4, -4)):
        star(p, pt, 3, tint(SILVER, 186))


def lunar_surface(p, w, h, top, t, compact):
    path = QPainterPath(P(0, top))
    path.quadTo(w * 0.49, top - (9 if compact else 15), w, top)
    p.strokePath(path, stroke(tint('#bad6f5', 95), 1.4))
    path.lineTo(w, h)
    path.lineTo(0, h)
    path.closeSubpath()
    g = QLinearGradient(0, top - 10, 0, h)
    g.setColorAt(0, QColor('#334158'))
    g.setColorAt(0.46, QColor(t['moon_ground']))
    g.setColorAt(1, QColor('#161d2b'))
    p.fillPath(path, g)
    if compact:
        return
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    for x, y, r in ((0.15, h - 6, 14), (0.72, h - 9, 10), (0.92, h - 4, 7)):
        p.setPen(stroke(tint(t['moon_rim'], 100), 0.9))
        p.setBrush(QColor('#141d2e'))
        p.drawEllipse(P(x * w, y), r, r * 0.29)
        p.setPen(Qt.NoPen)
        p.setBrush(tint(SILVER, 26))
        p.drawEllipse(P(x * w + 1, y + 1), r * 0.76, r * 0.17)
    for i in range(5):
        p.setBrush(tint('#060d20', 136))
        p.drawEllipse(P(w - 17 - i * 5, h - 12 + (i % 2) * 2), 1.55, 0.88)
    p.restore()
    # Keep flags and crystal in the unoccupied strip below both click targets.
    for x, d in ((0.30, -1), (0.82, 1)):
        p.save()
        p.translate(w * x, h - 2)
        p.rotate(d * 10)
        p.setPen(stroke(t['moon_rim'], 0.95))
        line(p, 0, 0, 0, -10)
        p.setBrush(QColor('#667894'))
        p.drawPolygon(QPolygonF([P(0, -10), P(7, -9), P(6.5, -5), P(0, -6)]))
        p.restore()
    p.setPen(stroke(SILVER, 0.65))
    p.setBrush(QColor('#818cf8'))
    x = w * 0.60
    p.drawPolygon(QPolygonF([P(x, h - 11), P(x + 3, h - 6), P(x, h - 4), P(x - 3, h - 6)]))


def shell(p, w, h, t, pill, compact, stops):
    p.save()
    cost_top, stars_bottom = stops
    path = QPainterPath()
    radius = h / 2 if pill else 14
    path.addRoundedRect(QRectF(0.6, 0.6, w - 1.2, h - 1.2), radius, radius)
    p.setClipPath(path, Qt.IntersectClip)
    gradient = QLinearGradient(0, 0, 0, h)
    gradient.setColorAt(0, tint(t['surface'], t['surface_alpha']))
    gradient.setColorAt(1, QColor(t['bg']))
    p.fillPath(path, gradient)
    if pill:
        for x in (6, w - 6):
            star(p, P(x, h / 2), 2.3, t['accent'])
    else:
        rng = Random(731)
        p.setBrush(Qt.NoBrush)
        p.setPen(stroke(tint(t['border'], 22), 0.9))
        for r in (w * 0.44, w * 0.60):
            p.drawEllipse(P(w * 0.94, h * 0.03), r, r)
        for i in range(12 if compact else 44):
            # Fixed distribution across the edges and open areas. Never flicker with the readings.
            x = rng.uniform(3, w - 3)
            if i % 3 == 0:
                x = rng.uniform(3, 13) if i % 2 else w - rng.uniform(3, 13)
            y = rng.uniform(38, max(39, stars_bottom))
            color = ('#dbeafe', 'white', '#fde68a')[0 if i % 20 < 10 else 1 if i % 20 < 17 else 2]
            alpha = rng.randint(65, 158) if x < 15 or x > w - 15 else rng.randint(40, 84)
            disk(p, P(x, y), rng.uniform(0.6, 1.15), tint(color, alpha))
        if not compact:
            for i, k in enumerate((0.12, 0.36, 0.60, 0.86)):
                star(p, P(8 if i % 2 else w - 8, 38 + (stars_bottom - 38) * k), 3, tint(SILVER, 183))
        lunar_surface(p, w, h, cost_top, t, compact or h - cost_top < 16)
    p.strokePath(path, stroke(tint(ICE if pill else t['border'], 85 if pill else 55), 1))
    p.restore()


# Polylines in the unit glyph box. Independent strokes never get joined accidentally.
CONSTELLATION_SEGMENTS = {
    '0': (
        ((0.25, 0.14), (0.75, 0.14), (0.84, 0.50), (0.75, 0.86), (0.25, 0.86), (0.16, 0.50), (0.25, 0.14)),
        ((0.25, 0.86), (0.75, 0.14)),
    ),
    '1': (((0.30, 0.28), (0.54, 0.12), (0.54, 0.86)), ((0.28, 0.86), (0.78, 0.86))),
    '2': (((0.22, 0.28), (0.48, 0.13), (0.78, 0.26), (0.76, 0.45), (0.20, 0.86), (0.82, 0.86)),),
    '3': (
        ((0.22, 0.20), (0.76, 0.16), (0.74, 0.42), (0.42, 0.49), (0.80, 0.62), (0.74, 0.86), (0.22, 0.82)),
    ),
    '4': (((0.68, 0.86), (0.68, 0.14), (0.18, 0.62), (0.84, 0.62)),),
    '5': (
        ((0.78, 0.14), (0.26, 0.14), (0.22, 0.47), (0.66, 0.46), (0.82, 0.65), (0.68, 0.86), (0.22, 0.83)),
    ),
    '6': (
        (
            (0.74, 0.16),
            (0.36, 0.20),
            (0.18, 0.56),
            (0.30, 0.86),
            (0.74, 0.84),
            (0.82, 0.58),
            (0.52, 0.48),
            (0.18, 0.56),
        ),
    ),
    '7': (((0.20, 0.15), (0.82, 0.15), (0.40, 0.86)),),
    '8': (
        ((0.28, 0.16), (0.72, 0.16), (0.78, 0.36), (0.50, 0.49), (0.22, 0.36), (0.28, 0.16)),
        ((0.50, 0.49), (0.82, 0.66), (0.72, 0.86), (0.28, 0.86), (0.18, 0.66), (0.50, 0.49)),
    ),
    '9': (
        ((0.80, 0.44), (0.68, 0.14), (0.26, 0.16), (0.18, 0.42), (0.46, 0.52), (0.80, 0.44)),
        ((0.80, 0.44), (0.64, 0.80), (0.26, 0.86)),
    ),
    '~': (((0.12, 0.56), (0.34, 0.36), (0.66, 0.64), (0.88, 0.44)),),
    '-': (((0.21, 0.50), (0.79, 0.50)),),
}


def advance(ch):
    return 0.26 if ch == '.' else 0.62


@lru_cache(maxsize=80)
def glyph(ch, h):
    lines, stars = QPainterPath(), QPainterPath()
    w = h * advance(ch)
    if ch == '.':
        if h >= 30:
            stars.addPath(star_path(h * 0.105).translated(w / 2, h * 0.82))
        else:
            stars.addEllipse(P(w / 2, h * 0.82), 1.5, 1.5)
        return lines, stars
    seen = set()
    for stroke_points in CONSTELLATION_SEGMENTS.get(ch, CONSTELLATION_SEGMENTS['-']):
        for n, (x, y) in enumerate(stroke_points):
            pt = P(x * w, y * h)
            (lines.lineTo if n else lines.moveTo)(pt)
            if (x, y) in seen:
                continue
            seen.add((x, y))
            if (ch == '~' and len(seen) % 2 == 1) or (ch != '~' and h >= 30 and len(seen) % 3 == 0):
                stars.addPath(star_path(max(2.2 if ch == '~' else 3.2, h * 0.072)).translated(pt))
            else:
                r = 1.25 if h < 30 else max(1.7, h * 0.032)
                stars.addEllipse(pt, r, r)
    return lines, stars


def draw_number(p, rect, text, ink, right=False):
    p.save()
    units = sum(map(advance, text))
    h = (
        min(rect.height(), rect.width() / max(units, 4 * 0.62 + 0.26))
        if text != '~'
        else min(rect.height(), rect.width() / 0.62)
    )
    if right:
        origin = rect.right() - units * h
    else:
        origin = rect.left()
    p.translate(origin, rect.center().y() - h / 2)
    for ch in text:
        lines, stars = glyph(ch, h)
        p.strokePath(lines, stroke(SILVER if ink == '#eef4ff' else ink, max(1.5, h * 0.032)))
        p.fillPath(stars, QColor('#ffffff' if ink == '#eef4ff' else ink))
        p.translate(advance(ch) * h, 0)
    p.restore()


def slopes(points):
    """Monotone Hermite tangents. Limit both ends of each interval together."""
    if len(points) < 2:
        return [0.0] * len(points)
    sec = [(b.y() - a.y()) / (b.x() - a.x()) for a, b in zip(points, points[1:])]
    m = [sec[0]] + [0.0 if a * b <= 0 else (a + b) / 2 for a, b in zip(sec, sec[1:])] + [sec[-1]]
    for i, d in enumerate(sec):
        if d == 0:
            m[i] = m[i + 1] = 0
            continue
        length = hypot(m[i] / d, m[i + 1] / d)
        if length > 3:
            m[i] *= 3 / length
            m[i + 1] *= 3 / length
    return m


def spline(points):
    path = QPainterPath(points[0])
    m = slopes(points)
    for i, (a, b) in enumerate(zip(points, points[1:])):
        dx = (b.x() - a.x()) / 3
        path.cubicTo(a + P(dx, dx * m[i]), b - P(dx, dx * m[i + 1]), b)
    return path, m[-1]


def reticle(p, center, r, color):
    p.save()
    p.setPen(stroke(color, 1.05))
    p.setBrush(Qt.NoBrush)
    p.translate(center)
    p.drawEllipse(P(), r, r)
    for _ in range(4):
        line(p, 0, r - 1.4, 0, r + 2.5)
        p.rotate(90)
    p.restore()


def comet_plot(p, runs, box, ink, t, selected, hovering, latest):
    p.save()
    p.setPen(stroke(tint('#94a3b8', 24), 0.8))
    x, y, w, h = box.getRect()
    for i in range(9):
        line(p, x + i * w / 8, y, x + i * w / 8, y + h)
    for i in range(5):
        line(p, x, y + i * h / 4, x + w, y + i * h / 4)
    peak = min((pair for run in runs for pair in run), key=lambda pair: pair[1].y(), default=None)
    fill = QLinearGradient(0, y, 0, y + h)
    fill.setColorAt(0, tint(ink, 68))
    fill.setColorAt(1, tint(ink, 0))
    for run in runs:
        dots = [pt for _, pt in run]
        path, slope = spline(dots)
        if len(dots) > 1:
            area = QPainterPath(path)
            area.lineTo(dots[-1].x(), y + h)
            area.lineTo(dots[0].x(), y + h)
            area.closeSubpath()
            p.fillPath(area, fill)
            p.strokePath(path, stroke(ink, 2.2))
        for idx, pt in run:
            disk(p, pt, 2.4, ink)
            if hovering and idx == selected:
                reticle(p, pt, 5.6, t['fg'])
        if run[-1][0] == latest:
            end = dots[-1]
            if len(dots) > 1:
                p.save()
                p.setClipRect(box.adjusted(-3, -4, 4, 4), Qt.IntersectClip)
                p.translate(end)
                p.rotate(degrees(atan2(slope, 1.0)))
                length = 48 if slope < 0 else 16 if slope > 0 else 28
                length = min(length, hypot(end.x() - dots[0].x(), end.y() - dots[0].y()))
                tail = QLinearGradient(0, 0, -length, 0)
                tail.setColorAt(0, tint('#dbfff8', 215))
                tail.setColorAt(1, tint(ink, 0))
                p.setBrush(tail)
                p.setPen(Qt.NoPen)
                p.drawPolygon(QPolygonF([P(0, 0), P(-length, -5), P(-length, 5)]))
                p.setPen(QPen(tail, 1))
                for dy in (-3, 0, 3):
                    line(p, 0, 0, -length, dy)
                if slope < 0:
                    for at, dy in ((0.55, -3), (0.74, 2), (0.86, -1)):
                        disk(p, P(-length * at, dy), 0.83, tint(SILVER, 175))
                p.restore()
            glow(p, end, 11, ink, 155)
            disk(p, end, 3.8, 'white')
    if peak:
        star(p, peak[1] - P(0, 9), 4.2, t['fg'])
    p.restore()


# Coordinates and aspect ratios as projected in the supplied J2000 reference.
CASSIOPEIA_5 = ((0, 0.107), (0.307, 0.703), (0.549, 0.323), (0.823, 1), (1, 0))
BIG_DIPPER_7 = (
    (0, 0.860),
    (0.231, 0.430),
    (0.399, 0.503),
    (0.608, 0.537),
    (0.708, 1),
    (1, 0.673),
    (0.971, 0),
)


def fit_true_aspect(rect, aspect):
    h = min(rect.height(), rect.width() / aspect)
    box = QRectF(0, 0, h * aspect, h)
    box.moveCenter(rect.center())
    return box


def sky_points(box, ticks):
    if ticks == 5:
        aspect, stars = 3.068, CASSIOPEIA_5
    elif ticks == 7:
        aspect, stars = 3.219, BIG_DIPPER_7
    else:
        aspect = 3.2
        stars = tuple((i / max(1, ticks - 1), 0.25 + 0.5 * (i % 2)) for i in range(ticks))
    area = fit_true_aspect(box.adjusted(6, 6, -6, -6), aspect)
    return [P(area.x() + area.width() * x, area.y() + area.height() * y) for x, y in stars]


def lit_chain(points, percent):
    """Return the lit polyline and number of stars reached, excluding the dotted bowl closure."""
    if not points or not percent or percent <= 0:
        return [], 0
    if percent >= 100:
        return points, len(points)
    lengths = [hypot(b.x() - a.x(), b.y() - a.y()) for a, b in zip(points, points[1:])]
    remaining = sum(lengths) * percent / 100
    path = [points[0]]
    for a, b, d in zip(points, points[1:], lengths):
        if remaining < d - 1e-9:
            reached = len(path)
            if remaining > 1e-9:
                path.append(a + (b - a) * (remaining / d))
            return path, reached
        path.append(b)
        remaining -= d
    return path, len(path)


def constellation_bar(p, box, percent, ticks, band, t):
    p.save()
    points = sky_points(box, ticks)
    color = t['quota_bar'][band]
    p.setBrush(QColor(SKY))
    p.setPen(stroke('#1e2d48', 1))
    p.drawRoundedRect(box, 6, 6)
    p.setPen(QPen(tint(t['border'], 32), 0.8, Qt.DashLine))
    line(p, box.left() + 6, box.center().y(), box.right() - 6, box.center().y())
    p.setFont(font(9))
    p.setPen(QColor('#748dab'))
    caption = {5: 'Cassiopeia', 7: 'Ursa Major'}.get(ticks, '')
    if points and points[0].x() - box.left() > 58:
        p.drawText(box.adjusted(5, 0, 0, -4), Qt.AlignLeft | Qt.AlignBottom, caption)
    if ticks == 7:
        full = percent is not None and percent >= 100
        p.setPen(QPen(tint(color if full else '#6884ac', 155 if full else 85), 1.1, Qt.DashLine))
        p.drawLine(points[3], points[6])
    p.setPen(stroke('#334968', 1.5))
    p.drawPolyline(QPolygonF(points))
    lit, n = lit_chain(points, percent)
    if len(lit) > 1:
        p.setPen(stroke(color, 2.2))
        p.drawPolyline(QPolygonF(lit))
    for i, pt in enumerate(points):
        if i >= n:
            p.setBrush(QColor(t['surface']))
            p.setPen(stroke('#607da2', 1.1))
            p.drawEllipse(pt, 2.2, 2.2)
        elif i in (0, 2, ticks - 1):
            star(p, pt, 4.8, color)
            disk(p, pt, 1.35, 'white')
        else:
            p.setPen(stroke('white', 0.8))
            p.setBrush(QColor(color))
            p.drawEllipse(pt, 2.6, 2.6)
    if lit and percent < 100:
        p.setPen(stroke(color, 1.15))
        p.setBrush(Qt.white)
        p.drawEllipse(lit[-1], 2.3, 2.3)
        if band == 'severe':
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(lit[-1], 5.2, 5.2)
    p.restore()


@lru_cache(maxsize=20)
def font(size, bold=False):
    f = QFont('Segoe UI')
    f.setPixelSize(size)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


def dial_arcs(percent, ticks):
    """Clockwise depletion. The 7.5 degree gap is outside the measured arc."""
    step = 360 / ticks
    sweep = step - 7.5
    used = ticks * (1 - max(0, min(100, percent or 0)) / 100)
    for i in range(ticks):
        depleted = max(0, min(1, used - i))
        yield 90 - step * i - 3.75, sweep, depleted


def polar_dial(p, box, percent, ticks, text, t, rise=1):
    p.save()
    p.translate(box.center())
    p.setBrush(Qt.NoBrush)
    pen = QPen(tint(t['border'], 48), 0.8, Qt.DotLine)
    p.setPen(pen)
    p.drawEllipse(P(), 13.9, 13.9)
    for a in (0, 90, 180):
        p.save()
        p.rotate(a)
        p.setPen(stroke(tint(t['border'], 160), 1))
        line(p, 18.5, 0, 20.7, 0)
        p.restore()
    ring = QRectF(-16.5, -16.5, 33, 33)
    front = None
    for i, (a, length, used) in enumerate(dial_arcs(percent, ticks)):
        p.setPen(QPen(QColor(t['track']), 3, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(ring, round(a * 16), -round(length * 16))
        start = a - length * used
        if used < 1 and front is None:
            front = start
        visible = length * (1 - used) * min(1, max(0, rise * ticks - i))
        if visible > 0:
            p.setPen(QPen(QColor(t['green']), 3, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(ring, round(16 * start), -round(16 * visible))
    star(p, P(0, -21.6), 3.8, '#f4f8ff')
    if front is not None and percent and percent < 100 and rise == 1:
        angle = radians(front)
        # Place the bead on the inner edge of the arc, independent of text length.
        pt = P(15.8 * cos(angle), -15.8 * sin(angle))
        disk(p, pt, 2.85, t['surface'])
        disk(p, pt, 2.25, t['accent'] if ticks == 5 else t['star_gold'])
    f = font(11, True)
    p.setFont(f)
    p.setPen(QColor(t['fg'] if percent is not None else t['muted']))
    p.scale(min(1, 24 / max(1, QFontMetricsF(f).horizontalAdvance(text))), 1)
    p.drawText(QRectF(-21, -9, 42, 18), Qt.AlignCenter, text)
    p.restore()


def black_hole(p, center, color):
    p.save()
    p.translate(center)
    p.rotate(-26)
    disk(p, P(), 4.3, '#02030a')
    p.setPen(stroke(color, 1.3))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(P(), 4, 4)
    p.drawArc(QRectF(-7, -1.8, 14, 3.6), 155 * 16, 230 * 16)
    p.restore()


def spectrum_bar(p, box, percent, t):
    p.save()
    p.setPen(stroke(tint('white', 98), 0.8))
    for i in range(1, 64):
        x = box.x() + box.width() * i / 64
        line(p, x, box.bottom() - 1, x, box.bottom() - (5 if i % 4 == 0 else 3))
    p.setPen(stroke(t['danger'] if percent >= 95 else '#364d73', 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(box, 4, 4)
    if percent >= 95:
        black_hole(p, P(box.right() - 7, box.center().y()), '#ff8862')
    p.restore()


def binary_star(p, center, state, color, now=None):
    p.save()
    p.translate(center)
    lit = state in ('match', 'likely_match', 'uncertain', 'retry', 'likely_mismatch', 'mismatch')
    p.setBrush(Qt.NoBrush)
    p.setPen(stroke(tint('#9cb7e5', 120 if lit else 66), 1))
    p.rotate(-24)
    p.drawEllipse(P(), 13.4, 5.8)
    ang = (
        now * pi
        if now is not None
        else {'mismatch': pi, 'likely_mismatch': pi, 'retry': 1.24, 'uncertain': 1.24}.get(state, -0.26)
    )
    disk(p, P(13.4 * cos(ang), 5.8 * sin(ang)), 2.45, color if lit or now is not None else '#647894')
    p.rotate(24)
    if lit:
        glow(p, P(), 13, color, 100)
        star(p, P(), 10, color)
        disk(p, P(), 2.1, '#f8fffd')
        if state in ('uncertain', 'retry'):
            p.setPen(QColor(color))
            p.setFont(font(11, True))
            p.drawText(P(8, -5), '?')
        if state == 'mismatch':
            p.rotate(45)
            p.setPen(stroke(color, 1.35))
            for _ in range(4):
                line(p, 6, 0, 10, 0)
                p.rotate(90)
    else:
        p.setPen(stroke(color, 1.25))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(P(), 5.1, 5.1)
    p.restore()


def moon_ant(p, box, phase=0):
    p.save()
    p.translate(box.center() + P(-2 * phase, 0))
    p.scale(0.94, 0.94)
    step = sin(phase * 4 * pi) * 1.65
    p.setPen(stroke('#acbdd5', 1.25))
    for i, x in enumerate((-5, -1, 5, 9)):
        line(p, x, 4, x + (-3 if i < 2 else 3) + step * (-1) ** i, 9)
    p.setBrush(QColor('#475569'))
    for x, y, rx, ry in ((7, 1.9, 5.9, 4.7), (1, 1, 3.7, 3.4), (-5, -2, 5.3, 5)):
        p.drawEllipse(P(x, y), rx, ry)
    p.setBrush(tint('#bae6fd', 55))
    p.setPen(stroke('#cbd5e1', 1.35))
    p.drawEllipse(P(-5, -2), 8.8, 8.8)
    p.setPen(stroke('#fbfdff', 1.3))
    p.drawArc(QRectF(-12, -9, 14, 14), 110 * 16, 55 * 16)
    p.setPen(stroke('#101d33', 1.1))
    line(p, -7, -6, -9, -9)
    line(p, -4, -6, -3, -9)
    p.setBrush(Qt.NoBrush)
    smile = QPainterPath(P(-8, 0))
    smile.quadTo(-6, 2.7, -4, 0)
    p.drawPath(smile)
    for x in (-8, -4):
        disk(p, P(x, -2.6), 1.38, '#070b15')
        disk(p, P(x - 0.36, -3), 0.54, 'white')
    p.restore()


def icon(p, kind, center, size, ink, now=0):
    p.save()
    p.translate(center)
    p.scale(size / 20, size / 20)
    p.setPen(stroke(ink, 1.45))
    p.setBrush(Qt.NoBrush)
    if kind == 'theme':
        moon = QPainterPath()
        moon.addEllipse(P(), 7.2, 7.2)
        shadow = QPainterPath()
        shadow.addEllipse(P(3.4, -2.8), 6.7, 6.7)
        p.fillPath(moon.subtracted(shadow), QColor(ink))
        star(p, P(5, -4), 2.75, GOLD)
    elif kind == 'settings':
        p.drawEllipse(P(), 7.3, 7.3)
        p.rotate(45)
        for _ in range(2):
            p.drawEllipse(P(), 9.2, 3.2)
            p.rotate(90)
        disk(p, P(), 1.65, ink)
    elif kind == 'collapse':
        line(p, -5, -5, 5, 5)
        line(p, -5, 5, 5, -5)
        star(p, P(), 3.6, ICE)
    elif kind == 'satellite':
        p.rotate(-30)
        p.setBrush(QColor('#368bd8'))
        for x in (-9, 4):
            p.drawRect(QRectF(x, -2, 5, 5))
            line(p, x + 2.5, -2, x + 2.5, 3)
        p.setBrush(QColor(SILVER))
        p.drawRoundedRect(QRectF(-2, -4, 4, 9), 1, 1)
        for r in (4, 7):
            p.drawArc(QRectF(1 - r, -2 - r, 2 * r, 2 * r), 32 * 16, 55 * 16)
    elif kind == 'guard':
        p.drawEllipse(P(), 4.8, 4.8)
        p.rotate(-30)
        p.drawEllipse(P(), 9, 2.6)
        for angle in (38, 218):
            p.drawArc(QRectF(-8, -8, 16, 16), angle * 16, 104 * 16)
    elif kind == 'lock':
        reticle(p, P(), 6.1, ink)
        disk(p, P(), 1.9, '#2ed89a')
    elif kind == 'coin':
        disk(p, P(), 8, '#f59e0b')
        star(p, P(), 6.8, '#fff5b0')
    elif kind == 'dish':
        line(p, -5, 8, 0, 1)
        line(p, 5, 8, 0, 1)
        line(p, -6, 8, 6, 8)
        p.rotate(-33 + 14 * sin(now * tau / 1.6))
        p.setBrush(tint(ink, 60))
        p.drawChord(QRectF(-8, -10, 16, 13), 180 * 16, 180 * 16)
        line(p, 0, -4, 0, -9)
        disk(p, P(0, -9), 1.4, ink)
    elif kind == 'waiting':
        for i in range(3):
            amplitude = 0.62 + 0.38 * sin(tau * now - i * 1.7) if now else 1
            star(p, P(-6 + i * 6, 0), 3.4 * amplitude, ink)
    elif kind == 'pulse':
        draw_number(p, QRectF(-7, -10, 14, 20), '~', ink)
    p.restore()


def lock_icon():
    pix = QPixmap(36, 36)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.transparent)
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.Antialiasing)
        icon(p, 'lock', P(9, 9), 18, ICE)
    return QIcon(pix)


class Scene(LayerScene):
    motion_key = 'cosmos_motion'

    def scenery(self, p, w, h, t, pill, compact, layout):
        top = layout.cost_title.top if layout and layout.cost_title.height else h
        # Keep the lunar horizon above the single-line prices, including four-digit amounts.
        self.draw_backdrop(p, w, h, t, pill, compact, (min(h - 6, top + 2), top), shell)
        if self.moving and not pill and top > 80:
            for i, x in enumerate((0, w - 16)):
                band = QRectF(x, 38, 16, top - 38)
                self.add(
                    band, lambda painter, now, b=band, index=i: meteors(painter, b, now, index, self.speed)
                )

    def ant(self, p, box):
        start = getattr(self, 'walk_start', -math.inf)
        if self.enabled and self.last - start < 1.6:
            self.add(
                box.adjusted(-2, -4, 2, 4),
                lambda painter, now: moon_ant(painter, box, sin((now - start) * pi / 1.6)),
                start + 1.6,
            )
        else:
            moon_ant(p, box)

    def meter(self, p, box, chart, row, count, t):
        start = self.reset_at.get(row['window_minutes'], -math.inf)

        def paint(painter, now):
            percent = row['remaining_percent']
            fraction = min(1, (now - start) / 0.45)
            polar_dial(
                painter,
                box,
                row['time_left_percent'],
                count,
                row['clock_text'],
                t,
                min(1, (now - start) / 0.4),
            )
            constellation_bar(
                painter,
                chart,
                percent * fraction if percent is not None else None,
                count,
                row['alert_level'],
                t,
            )

        if self.enabled and self.last - start < 0.45:
            self.add(box.united(chart).adjusted(-4, -7, 2, 2), paint, start + 0.45)
        else:
            paint(p, self.last)


def meteors(p, band, now, index, speed):
    period = max(1.2, 3.2 - min(2, speed * 0.015))
    cycle = now / period + 0.48 * index
    f = (cycle % 1) * period / 0.38
    if f >= 1:
        return
    p.save()
    p.setClipRect(band, Qt.IntersectClip)
    x = band.left() + 13 - f * 10
    y = band.top() + 12 + max(0, band.height() - 58) * ((int(cycle) * 0.618 + index * 0.3) % 1) + f * 40
    tip = P(x, y)
    tail = tip + P(5, -20)
    g = QLinearGradient(tail, tip)
    g.setColorAt(0, tint(SILVER, 0))
    g.setColorAt(1, tint(SILVER, 225 * sin(pi * f)))
    p.setPen(QPen(g, 1.25))
    p.drawLine(tail, tip)
    disk(p, tip, 1.4, tint('white', 255 * sin(pi * f)))
    p.restore()

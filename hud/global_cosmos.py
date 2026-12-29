"""Click-through night sky for Codex, with a separate narrow animation strip."""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import math
import os
from random import Random
import time

from PySide6.QtCore import QEasingCurve, QPointF as P, QRectF, QRect, Qt, QTimeLine, QTimer
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll
from skin_cosmos import BIG_DIPPER_7, CASSIOPEIA_5, disk, glow, star, stroke, moon_ant, comet_head
from skin_scene import motion_allowed, tint


def client_frame(host):
    """Read just the live client bounds, including during a drag between capture frames."""
    if not host or not host.get('hwnd') or os.name != 'nt':
        return None
    user = windows_dll('user32')
    hwnd = wintypes.HWND(host['hwnd'])
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value != host.get('pid') or user.IsIconic(hwnd) or not user.IsWindowVisible(hwnd):
        return None
    rect, origin = wintypes.RECT(), wintypes.POINT()
    if not user.GetClientRect(hwnd, ctypes.byref(rect)) or not user.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    return dict(x=origin.x, y=origin.y, width=rect.right, height=rect.bottom)


def above_host(surface, host):
    # 只放到宿主正上方，不开启全桌面置顶，其他应用和 Astra 的交互窗口仍在前面。
    user = windows_dll('user32')
    user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    previous = user.GetWindow(host, 3)  # GW_HWNDPREV
    if previous == surface:
        return
    if previous and user.GetWindowLongPtrW(previous, -20) & 8:  # WS_EX_TOPMOST
        previous = None  # HWND_TOP of the regular window band
    user.SetWindowPos(surface, previous, 0, 0, 0, 0, 0x0213)  # no move/size/activation/owner change


def sparkle(p, pos, r, bright):
    glow(p, pos, 4.6*r, '#649ffe', bright*.24)
    star(p, pos, r, tint('#c5eaff', bright))
    disk(p, pos, max(.7, .24*r), tint('#ffffff', bright))


def moon(p, center, r):
    p.save()
    p.translate(center)
    p.rotate(-27)
    glow(p, P(), r*2.9, '#6b9ee9', 58)
    globe = QPainterPath()
    globe.addEllipse(P(), r, r)
    g = QRadialGradient(P(r*.63, -r*.6), 1.68*r)
    for f, c, a in ((0,'#fffce0',243),(.44,'#cbdff3',232),(.8,'#658dc9',175),(1,'#264577',100)):
        g.setColorAt(f, tint(c,a))
    p.fillPath(globe, g)
    p.setClipPath(globe, Qt.IntersectClip)
    rng = Random(803)
    for _ in range(105):
        c = P(r*rng.uniform(-1,1), r*rng.uniform(-1,1))
        size = r*(.014+.20*rng.random()**5)
        p.setPen(Qt.NoPen)
        p.setBrush(tint('#ffffff', 68))
        p.drawEllipse(c+P(.45,.7), size, .88*size)
        p.setBrush(tint('#364973',rng.randrange(30,84)))
        p.drawEllipse(c, size, .9*size)
    shade = QRadialGradient(P(-.51*r, -.15*r), 1.14*r)
    shade.setColorAt(0, tint('#060e20',242))
    shade.setColorAt(.86,tint('#0b1731',225))
    shade.setColorAt(1, tint('#1f3461',0))
    p.fillPath(globe, shade)
    p.strokePath(globe, stroke(tint('#d4eaff',154),1.7))
    p.restore()


def horizon(p, w, h):
    # 只在底边留出窄窄的月面，中央抬升幅度小于两侧。
    p.save()
    p.translate(0,h)
    rng = Random(701)
    for base, relief, ink in ((5,12,'#6685ba'), (2,9,'#304976'), (0,6,'#101d36')):
        path = QPainterPath(P(-1,1))
        for x in range(-2, w+7, 5):
            outer = abs(2*x/w-1)**4
            y = base + relief*(.36+.28*math.sin(x*.043)+rng.random()*.32)*(.32+outer)
            path.lineTo(x,-y)
        path.lineTo(w+4,1)
        path.closeSubpath()
        p.fillPath(path,tint(ink,208))
        p.strokePath(path,stroke(tint('#c9eaff',114 if base==5 else 55),.8))
    if w >= 960:
        p.save()
        p.translate(w*.795,-17)
        p.scale(.62,.62)
        moon_ant(p,QRectF(-21,-20,42,41))
        p.restore()
    p.restore()


@lru_cache(maxsize=1)
def _nebula():
    # 先在小画布上混合冷暖云气和尘带，合成时统一压低透明度，避免重叠处遮住文字。
    cloud = QImage(640, 384, QImage.Format_ARGB32_Premultiplied)
    cloud.fill(QColor('#01030b'))
    rng = Random(914)
    with QPainter(cloud) as q:
        glow(q, P(78,65), 242, '#180e4d', 170)
        glow(q, P(495,360), 246, '#002659', 140)
        for radius, count in ((108, 42), (42, 108), (14, 280)):
            for _ in range(count):
                x = rng.uniform(-32, 672)
                axis = 331 - .43*x + 20*math.sin(x*.023)
                offset = rng.gauss(0, radius*.32 + 19)
                color = '#0844a0' if offset < 0 else '#501787'
                if abs(offset) < 10:
                    color = '#01030b'
                glow(q, P(x,axis+offset), radius*rng.uniform(.4,1.2), color, 122)
        # 把透明度直接烘进纹理。向下渐淡，给输入框的灰色提示字留出对比度。
        fade = QLinearGradient(0,cloud.height()*.66,0,cloud.height()*.81)
        fade.setColorAt(0, QColor(0,0,0,25))
        fade.setColorAt(1, QColor(0,0,0,6))
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.fillRect(cloud.rect(), fade)
    return cloud


@lru_cache(maxsize=1)
def _starlight():
    # 原尺寸平铺，缩放窗口时保持星点大小和间距。静态纹理只在首次使用时生成。
    stars = QImage(1152, 768, QImage.Format_ARGB32_Premultiplied)
    stars.fill(Qt.transparent)
    rng = Random(909)
    # 每个 12px 网格最多一颗星，错开位置，限制星点叠加后的亮度。
    groups = ((1060,.54,32), (450,.81,40), (120,1.10,41))
    columns = stars.width()//12
    cells = rng.sample(range(columns*(stars.height()//12)), sum(n for n, _, _ in groups) + 40)

    def position():
        row, col = divmod(cells.pop(), columns)
        return P(col*12+rng.uniform(2,10), row*12+rng.uniform(2,10))

    with QPainter(stars) as q:
        q.setRenderHint(QPainter.Antialiasing)
        # 暗星和星位保持原样，只为最亮一档保留高光坐标。
        bright = []
        for count, radius, alpha in groups:
            q.setPen(stroke(tint('#b0d8ff', alpha), 2*radius))
            points = [position() for _ in range(count)]
            q.drawPoints(points)
            if radius >= 1:
                bright.extend(points)
        while cells:
            point = position()
            glow(q, point, 7, '#69aeff', 10)
            star(q, point, 3.2, tint('#c5eaff', 33))
            bright.append(point)
    return stars, bright


def _bright_stars(p, w, h, tile, points):
    # 高光沿用平铺星图的坐标，向标题栏下方和阅读区两侧渐强，避开左栏文字与输入框。
    sidebar = max(265, w*.17)
    for col, dx in enumerate(range(0, w, tile.width())):
        for row, dy in enumerate(range(0, h, tile.height())):
            for rank, point in enumerate(points, start=col+3*row):
                x, y = dx+point.x(), dy+point.y()
                if x >= w or y >= h*.75-12 or y < 46:
                    continue
                left = min((x-sidebar)/60, (.30-x/w)*14)
                right = (x/w-.73)*8
                upper = min((x-sidebar*.6)/64, (.19-y/h)*15)
                strength = min(1., max(left, right, upper))
                if strength <= 0:
                    continue
                center = P(x, y)
                warm = rank % 5 == 1
                core = '#ffe2bc' if warm else '#e2f2ff'
                halo = '#ffb872' if warm else '#77baff'
                light = strength * (1., .42, .22, .56, .32, .72, .28)[rank % 7]
                glow(p, center, 4+8*light, halo, 26*light)
                glow(p, center, 2+2*light, halo, 38*light)
                disk(p, center, .72+.49*light, tint(core, 160*light))
                if light > .85:
                    star(p, center, 3.9, tint('#ffffff', 95*light))


def paint_sky(p, w, h):
    """Paint the static layer only when Qt invalidates the window."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setClipRect(QRectF(0,0,w,h), Qt.IntersectClip)
    side, cap = min(210, w*.17), min(108, h*.15)
    full = QRectF(0,0,w,h)
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(full, _nebula())
    # 星点随窗口平铺，底部减弱亮度，不需要读取输入内容或跟踪每行文字。
    tile, bright = _starlight()
    stars = QBrush(tile)
    split = round(h*.75)
    p.fillRect(QRect(0,0,w,split), stars)
    p.setOpacity(.60)
    p.fillRect(QRect(0,split,w,h-split), stars)
    p.restore()
    _bright_stars(p, w, h, tile, bright)
    for x, y, dx, dy in ((0,0,side,0), (w,0,-side,0), (0,0,0,cap)):
        wash = QLinearGradient(x,y,x+dx,y+dy)
        for f, color, strength in ((0,'#01030a',58),(.15,'#051026',22),
                                   (.54,'#0a1a37',9),(1,'#10204a',0)):
            wash.setColorAt(f,tint(color,strength))
        p.fillRect(QRectF(min(x,x+dx),min(y,y+dy),abs(dx) or w,abs(dy) or h),wash)
    # 两侧星座来自浮窗同一份星图，亮星与辅线有意分开绘制。
    p.save()
    p.setOpacity(.38)
    for points, ox, oy, length, slope in (
        (CASSIOPEIA_5, w-side*.62, h*.40, min(181,h*.21), 1),
        (BIG_DIPPER_7, side*.53, h*.81, min(155,h*.22), -1),
    ):
        dots = [P(ox+slope*(v-.5)*min(64,side*.48), oy+slope*u*length) for u,v in points]
        p.setPen(stroke(tint('#a9caff',83), .72))
        for a,b in zip(dots,dots[1:]):
            p.drawLine(a,b)
        for i,dot in enumerate(dots):
            sparkle(p,dot,3.7 if i%2==0 else 2.15,180 if i%2==0 else 123)
    if w>=880 and h>=480:
        center = P(w-min(side*.54,99), min(h*.20,154))
        p.save()
        p.translate(center)
        p.rotate(-26)
        p.setBrush(Qt.NoBrush)
        for r in (1.72,2.12):
            p.setPen(stroke(tint('#b9d7ff',74 if r<2 else 39),.76))
            p.drawEllipse(P(), r*side*.20, r*side*.12)
        sparkle(p,P(side*.34,0),3.1,220)
        p.restore()
        p.save()
        p.setOpacity(.32)
        moon(p,center,min(side*.15,29))
        p.restore()
    for x,y,r in ((.12,.035,3.5),(.24,.012,2.3),(.75,.048,3.4),(.823,.019,3.0),
                  (.024,.29,4),(.985,.85,4.2),(.055,.92,3.4),(.89,.965,3.8)):
        sparkle(p,P(w*x,h*y),r,183)
    p.restore()
    horizon(p,w,h)
    rim = QLinearGradient(0,0,0,h)
    for pos,a in ((0,190),(.16,81),(.64,42),(1,140)):
        rim.setColorAt(pos,tint('#c8e0ff',a))
    p.setPen(QPen(rim,1.1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(.8,.8,w-1.6,h-1.6),10,10)
    p.restore()


def paint_flight(p, width, phase, active):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(min(1, phase*8, (1-phase)*8))
    def point(u):
        return P(u*width, 4+3*math.sin(u*math.pi))
    head = point(phase)
    tail = point(max(0,phase-min(.40, (180 if active else 108)/width)))
    path = QPainterPath(tail)
    path.quadTo((tail+head)*.5+P(0,1),head)
    ink = '#66f4dd' if active else '#a0caff'
    for size,alpha in ((10,28),(4,82),(1.4,240)):
        beam = QLinearGradient(tail,head)
        beam.setColorAt(0,tint(ink,0))
        beam.setColorAt(.76,tint(ink,alpha*.55))
        beam.setColorAt(1,tint('#f0ffff',alpha))
        p.strokePath(path,QPen(beam,size,Qt.SolidLine,Qt.RoundCap))
    comet_head(p,head,ink,P(1,0))
    p.restore()


def paint_meteor(p, w, h, phase):
    # 流星逐渐拉长，末段收尾淡出。亮度集中在细芯，避免留下整条白线。
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(min(1., phase*6, (1-phase)*3.5))
    start, end = P(w-12,12), P(12,h-12)
    head = start + (end-start)*phase
    tail = start + (end-start)*max(0., phase-.55)
    beam = QLinearGradient(tail,head)
    beam.setColorAt(0,tint('#476df4',0))
    beam.setColorAt(.65,tint('#88bfff',60))
    beam.setColorAt(1,tint('#e3f8ff',162))
    p.setPen(QPen(beam,1.1))
    p.drawLine(tail,head)
    glow(p, head, 11, '#719fff', 56)
    star(p, head, 3.6, tint('#d9f4ff',168))
    disk(p, head, 1.2, tint('#ffffff',190))
    p.restore()


class _Decoration(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus |
                         Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

    def follow(self, bounds, host):
        if self.geometry() != bounds:
            self.setGeometry(bounds)
        if not self.isVisible():
            self.show()
            configure_hwnd(int(self.winId()))
        if os.name == 'nt':
            above_host(int(self.winId()), host)


class _Flight(_Decoration):
    """Animate a narrow strip alone, without repainting the entire client area."""
    def __init__(self):
        super().__init__()
        self.phase = 0.
        self.active = False
        self.speed = 0.
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.advance)
        self.next_at = 0.
        self.last = 0.

    def stop(self):
        self.timer.stop()
        self.hide()

    def advance(self):
        now = time.monotonic()
        velocity = min(460, 115 + self.speed*2.8) if self.active else 415
        self.phase += min(.12, now-self.last) * velocity / max(1,self.width())
        self.last = now
        if self.phase >= 1:
            self.stop()
            self.next_at = now + (.4 if self.active else 23)
        else:
            self.update()

    def sync(self, frame, active, speed):
        now = time.monotonic()
        self.speed = speed
        if active and not self.active:
            self.next_at = now
        self.active = active
        if not self.timer.isActive():
            if now < self.next_at:
                return
            self.last = now
            self.phase = 0.
            self.timer.start()
        rect = frame.geometry()
        self.follow(QRect(rect.x()+rect.width()//5, rect.y()+2, rect.width()*3//5, 22),
                    int(frame.winId()))

    def paintEvent(self, event):
        with QPainter(self) as p:
            paint_flight(p,self.width(),self.phase,self.active)


class _Meteor(_Decoration):
    """Short diagonal pass, scheduled by the existing host sync while idle."""
    def __init__(self):
        super().__init__()
        self.timeline = QTimeLine(1050, self)
        self.timeline.setEasingCurve(QEasingCurve.Linear)
        self.timeline.valueChanged.connect(lambda _: self.update())
        self.timeline.finished.connect(self.hide)
        self.next_at = time.monotonic() + 1.5
        self.lane = 0

    def stop(self):
        self.timeline.stop()
        self.hide()

    def sync(self, frame):
        # 从上方或两侧划过，避开输入区。两次划过之间没有流星动画计时器。
        lanes = ((.74,.08), (.96,.32), (.26,.11), (.89,.05))
        now = time.monotonic()
        if not self.isVisible():
            if now < self.next_at:
                return
            self.next_at = now + 15
            self.lane = (self.lane+1) % len(lanes)
            self.timeline.start()
        rect = frame.geometry()
        x, y = lanes[self.lane]
        w = min(316, round(rect.width()*.28))
        h = min(round(w*.47), rect.height()//4)
        area = QRect(rect.x()+round((rect.width()-w)*x), rect.y()+round(rect.height()*y), w, h)
        below = frame.flight if frame.flight.isVisible() else frame
        self.follow(area, int(below.winId()))

    def paintEvent(self, event):
        with QPainter(self) as p:
            paint_meteor(p,self.width(),self.height(),self.timeline.currentValue())


class SkyFrame(_Decoration):
    def __init__(self):
        super().__init__()
        self.flight = _Flight()
        self.meteor = _Meteor()

    def suspend(self):
        self.flight.stop()
        self.meteor.stop()
        self.hide()

    def dispose(self):
        self.suspend()
        self.flight.deleteLater()
        self.meteor.deleteLater()
        self.deleteLater()

    def sync(self, bounds, host, turn, motion):
        if bounds is None or bounds.width()<460 or bounds.height()<320:
            self.suspend()
            return
        self.follow(bounds, host)
        if motion and motion_allowed():
            generating = bool(turn.get('active') and not turn.get('first_wait') and not turn.get('tool_active'))
            self.flight.sync(self, generating, max(0, turn.get('speed_numeric') or 0))
            self.meteor.sync(self)
        else:
            self.flight.stop()
            self.meteor.stop()

    def paintEvent(self, event):
        with QPainter(self) as p:
            paint_sky(p,self.width(),self.height())

"""Click-through night sky for Codex, with a separate narrow animation strip."""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import math
import os
from random import Random
import time

from PySide6.QtCore import QEasingCurve, QPointF as P, QRectF, QRect, Qt, QTimeLine
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll
from skin_cosmos import BIG_DIPPER_7, CASSIOPEIA_5, disk, glow, star, stroke, moon_ant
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


def paint_meteor(p, w, h, phase, size, brightness, rightward):
    # 流星逐渐拉长，末段收尾淡出。亮度集中在细芯，避免留下整条白线。
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(brightness * min(1., phase*6, (1-phase)*3.5))
    if rightward:
        p.translate(w, 0)
        p.scale(-1, 1)
    start, end = P(w-16,16), P(16,h-16)
    head = start + (end-start)*phase
    tail = start + (end-start)*max(0., phase-.55)
    beam = QLinearGradient(tail,head)
    beam.setColorAt(0,tint('#476df4',0))
    beam.setColorAt(.65,tint('#88bfff',60))
    beam.setColorAt(1,tint('#e3f8ff',162))
    p.setPen(QPen(beam,1.1*size))
    p.drawLine(tail,head)
    glow(p, head, 11*size, '#719fff', 56)
    star(p, head, 3.6*size, tint('#d9f4ff',168))
    disk(p, head, 1.2*size, tint('#ffffff',190))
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


class _Meteor(_Decoration):
    """Short diagonal pass, scheduled by the existing host sync while idle."""
    def __init__(self):
        super().__init__()
        self.timeline = QTimeLine(1050, self)
        self.timeline.setEasingCurve(QEasingCurve.Linear)
        self.timeline.valueChanged.connect(lambda _: self.update())
        self.timeline.finished.connect(self.hide)
        self.rng = Random()
        self.next_at = time.monotonic() + self.rng.uniform(4, 10)

    def stop(self):
        self.timeline.stop()
        self.hide()

    def _start_pass(self, now):
        # 只在生成时取样。窗口移动、缩放及生成状态变化均不重抽轨迹。
        rng = self.rng
        self.x, self.y = rng.random(), rng.random()
        self.rightward = rng.choice((True, False))
        self.span = rng.randint(174, 358)
        self.slope = rng.uniform(.22, .69)
        self.scale_factor = rng.uniform(.72, 1.35)
        self.brightness = rng.uniform(.52, 1.)
        if self.y > .75:
            self.brightness *= .65
        self.next_at = now + rng.uniform(22, 48)
        self.timeline.setDuration(rng.randint(650, 1450))
        self.timeline.start()

    def sync(self, frame):
        now = time.monotonic()
        if not self.isVisible():
            if now < self.next_at:
                return
            self._start_pass(now)
        # 只更新轨迹覆盖的小矩形；在窗口内按比例定位，给标题和底边留白。
        rect = frame.geometry()
        w = min(self.span, rect.width()//2)
        h = min(32 + round((w-32)*self.slope), rect.height()//3)
        x = round((rect.width()-w)*self.x)
        y = 36 + round((rect.height()-h-56)*self.y)
        self.follow(QRect(rect.x()+x, rect.y()+y, w, h), int(frame.winId()))

    def paintEvent(self, event):
        with QPainter(self) as p:
            paint_meteor(p, self.width(), self.height(), self.timeline.currentValue(),
                         self.scale_factor, self.brightness, self.rightward)


class SkyFrame(_Decoration):
    def __init__(self):
        super().__init__()
        self.meteor = _Meteor()

    def suspend(self):
        self.meteor.stop()
        self.hide()

    def dispose(self):
        self.suspend()
        self.meteor.deleteLater()
        self.deleteLater()

    def sync(self, bounds, host, motion):
        if bounds is None or bounds.width()<460 or bounds.height()<320:
            self.suspend()
            return
        self.follow(bounds, host)
        if motion and motion_allowed():
            self.meteor.sync(self)
        else:
            self.meteor.stop()

    def paintEvent(self, event):
        with QPainter(self) as p:
            paint_sky(p,self.width(),self.height())

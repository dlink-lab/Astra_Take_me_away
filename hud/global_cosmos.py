"""Click-through sky atlas for Codex, with a separate intermittent meteor."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
from functools import lru_cache
import os
from random import Random
import time

from PySide6.QtCore import QEasingCurve, QLineF, QPointF as P, QRectF, QRect, Qt, QTimeLine
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll
from sky_atlas import BEIJING, NAMES, project
from skin_cosmos import disk, glow, star, stroke, night_glow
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


@lru_cache(maxsize=1)
def _nebula():
    # 在完整面板的纵向比例上复用同一组微光，避免宽窗口把蓝光扩散到整块正文。
    cloud = QImage(380, 620, QImage.Format_ARGB32_Premultiplied)
    cloud.fill(tint('#000003', 4))
    with QPainter(cloud) as q:
        night_glow(q, cloud.width())
        # 左侧导航只留星点，微光在对话区渐入，避免铺一整层底色。
        fade = QLinearGradient(cloud.width()*.22, 0, cloud.width()*.31, 0)
        fade.setColorAt(0, Qt.transparent)
        fade.setColorAt(1, Qt.black)
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.fillRect(cloud.rect(), fade)
    return cloud


def _labels(p, w, h, figures, english):
    # 用可见节点的重心作锚点。文字只在星座附近避让，避免跑到相邻星座。
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(12)
    p.setFont(font)
    metrics = p.fontMetrics()
    placed = []
    for name, edges in sorted(figures.items(), key=lambda item: -len(item[1])):
        points = {(x, y) for x1,y1,x2,y2 in edges for x,y in ((x1,y1), (x2,y2))
                  if 0 < x < w and 0 < y < h}
        if len(points) < 2:
            continue
        x = sum(a for a,b in points)/len(points)
        y = sum(b for a,b in points)/len(points)
        text = name if english else NAMES[name]+'座'
        width = metrics.horizontalAdvance(text)+6
        for dx,dy in ((0,17), (0,-17), (width*.6,0), (-width*.6,0)):
            rect = QRectF(x+dx-width/2, y+dy-9, width, 18)
            if not QRectF(8,42,w-16,h-72).contains(rect):
                continue
            if any(rect.intersects(other) for other in placed):
                continue
            if any(rect.contains(P(a,b)) for a,b in points):
                continue
            p.setPen(tint('#bddcff', 132))
            p.drawText(rect, Qt.AlignCenter, text)
            placed.append(rect.adjusted(-6,-4,6,4))
            break


def _draw_atlas(p, w, h, timestamp, location, labels, english):
    dots, figures = project(timestamp, location, w, h)
    # 先在独立透明层按星等和 B-V 色指数分批画点，星座连线共用同一组投影坐标。
    image = QImage(w,h,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    groups = {}
    highlights = []
    density = min(1., max(.54, w/1400))
    colors = ('#b9dcff', '#eff6ff', '#ffe2bd')
    with QPainter(image) as q:
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(stroke(tint('#b6d5ff', 198), .98*density))
        q.drawLines([QLineF(*edge) for edges in figures.values() for edge in edges])
        for x,y,mag,ci in dots:
            color = colors[0 if ci < .25 else 1 if ci < .9 else 2]
            level = min(7, max(0, int(mag)))
            point = P(x,y)
            groups.setdefault((level,color),[]).append(point)
            if mag < 3.4:
                strength = min(1., (4-mag)/4)
                glow(q, point, (5+12*strength)*density**2, color, 187*strength)
                if mag < 2.3:
                    star(q, point, (3.1+5*strength)*density, tint(color,255))
                if 40 < y < .74*h and (y < .17*h or x > .76*w or .19*w < x < .28*w):
                    highlights.append((point, strength, color))
        for (level,color), points in sorted(groups.items(), reverse=True):
            diameter = (4.6,4.1,3.5,3.,2.5,2.1,1.76,1.44)[level]
            alpha = (255,255,255,255,255,251,234,206)[level]
            q.setPen(stroke(tint(color, alpha), diameter*density))
            q.drawPoints(points)
        # 上方保留亮星，正文随背景微光减弱逐步提亮，输入区单独限亮。
        fade = QLinearGradient(0,0,0,h)
        for pos, alpha in ((0,64), (.20,49), (.42,54), (.69,54), (.78,26)):
            fade.setColorAt(pos, QColor(0,0,0,alpha))
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.fillRect(image.rect(), fade)
    p.drawImage(0,0,image)
    for point, strength, color in highlights:
        glow(p, point, 3+10*strength, color, 77*strength)
        disk(p, point, .8+strength, tint(color, 244*strength))
        if strength > .58:
            star(p, point, 4, tint('#ffffff', 96*strength))
    if labels:
        _labels(p,w,h,figures,english)
    return len(dots), len(figures)


def paint_sky(p, w, h, *, timestamp=None, location=BEIJING, labels=False, english=False):
    """Paint the current sky, or a specific UTC instant for a reproducible preview."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setClipRect(QRectF(0,0,w,h), Qt.IntersectClip)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(0,0,w,h), _nebula())
    counts = _draw_atlas(p,w,h,time.time() if timestamp is None else timestamp,location,labels,english)

    rim = QLinearGradient(0,0,0,h)
    for pos,a in ((0,190),(.16,81),(.64,42),(.94,0)):
        rim.setColorAt(pos,tint('#c8e0ff',a))
    p.setPen(QPen(rim,1.1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(.8,.8,w-1.6,h-1.6),10,10)
    p.restore()
    return counts


def _render_chart(w, h, timestamp, location, labels, english):
    # 工作线程只画 QImage，不访问 QWidget 或窗口句柄。
    image = QImage(w,h,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        counts = paint_sky(p, w, h, timestamp=timestamp, location=location,
                           labels=labels, english=english)
    return image, counts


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
        self.renderer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='astra-sky')
        self.pending = self.pending_key = self.chart = self.chart_key = None
        self.counts = (0, 0)

    def suspend(self):
        self.meteor.stop()
        self.hide()

    def dispose(self):
        self.suspend()
        self.renderer.shutdown(wait=True, cancel_futures=True)
        self.meteor.deleteLater()
        self.deleteLater()

    def _sync_chart(self, location, labels, english, moving):
        # 复用窗口跟随节拍。每 15 秒按当前时刻校正，切回窗口时不补算错过的帧。
        instant = int(time.time()//15)*15
        if not moving and self.chart_key:
            instant = self.chart_key[2]
        key = (self.width(), self.height(), instant, tuple(location), labels, english)
        if self.pending is not None:
            if not self.pending.done():
                return
            image, counts = self.pending.result()
            self.pending = None
            # 计算期间窗口或观测地可能已切换。最多保留一个在途任务。
            if self.pending_key == key:
                self.chart, self.counts, self.chart_key = image, counts, key
                self.update()
        if self.chart_key != key:
            self.pending_key = key
            self.pending = self.renderer.submit(_render_chart, *key)

    def sync(self, bounds, host, motion, location=BEIJING, labels=False, english=False):
        if bounds is None or bounds.width()<460 or bounds.height()<320:
            self.suspend()
            return
        self.follow(bounds, host)
        moving = motion and motion_allowed()
        self._sync_chart(location, labels, english, moving)
        if moving:
            self.meteor.sync(self)
        else:
            self.meteor.stop()

    def paintEvent(self, event):
        if self.chart is not None:
            with QPainter(self) as p:
                p.drawImage(0,0,self.chart)

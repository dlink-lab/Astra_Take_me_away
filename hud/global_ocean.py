"""Sunlit shallows for the click-through Codex ocean preview."""
from math import pi, sin
from random import Random
import time

from PySide6.QtCore import QEasingCurve, QPointF as P, QRect, QRectF, Qt, QTimeLine
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient

from global_view import CachedScene, Decoration, SCENE_TIMING
from skin_scene import motion_allowed, tint
import skin_ocean as ocean
from skins import hud_theme


def _surface(p, w, horizon, night):
    # 让太阳露出水面，在标题和工具按钮之间留出一条清透的天空。
    sky = QLinearGradient(0, 0, 0, horizon+15)
    sky.setColorAt(0, tint('#263e97' if night else '#69bffc', 172))
    sky.setColorAt(.45, tint('#276ba8' if night else '#c5edff', 115))
    sky.setColorAt(horizon/(horizon+15), tint('#799fda' if night else '#fff3bc', 201))
    sky.setColorAt(1, Qt.transparent)
    p.fillRect(QRectF(0, 0, w, horizon+15), sky)
    for cx, cy, r in ((.12,.43,10), (.34,.59,7), (.57,.25,9), (.91,.54,12)):
        x, y = w*cx, horizon*cy
        for dx,dy,size in ((-1.5,0,.68),(-.6,-.32,1.),(.5,0,.81),(1.42,.12,.55)):
            ocean.disk(p, x+dx*r, y+dy*r, r*size, tint('white', 135))

    x, y = w*.714, horizon-8
    radius = min(30.,horizon*.39)
    halo = QRadialGradient(P(x,y), radius*3.6)
    halo.setColorAt(0, tint('#9cdeff' if night else '#fffba8', 204))
    halo.setColorAt(1, Qt.transparent)
    p.fillRect(QRectF(x-radius*4,0,radius*8,horizon), halo)
    ocean.disk(p, x, y, radius*1.22, tint('#9cd7f7' if night else '#fff8bf', 170))
    ocean.disk(p, x, y, radius, '#74bdfb' if night else '#ff9c31')
    ocean.disk(p, x, y-2, radius-2, '#e4fcff' if night else '#ffcf48')
    p.setBrush(Qt.NoBrush)
    p.setPen(ocean.stroke(tint('#b8d7ff' if night else ocean.NAVY, 174), 1.4))
    for dx,dy,size in ((-2.6,-1.1,8),(-1.88,-1.54,5),(2.15,-.79,6)):
        a, b = x+dx*radius, y+dy*radius
        for side in (-1,1):
            ocean.curve(p, a,b, a+side*size*.32,b-3, a+side*size*.60,b-3, a+side*size,b-2)


def _water(p, w, h, y, night):
    # 顶部双层波峰。沿海面向下拉出长短不一、逐渐消散的透光带。
    back = ocean.wave(w, 3.5, 114).translated(0, y-4)
    ocean.below(p, w, h, back, tint('#07699e' if night else '#70d6ea', 68 if night else 18))
    p.strokePath(back, ocean.stroke(tint('white', 210), 2.2))
    crest = ocean.wave(w, 4.4, 166).translated(0, y)
    sea = QLinearGradient(0, y, 0, h)
    # 深色背景用青蓝浪缘和透光带，水下不叠大面积的浅白色。
    stops = ((0,'#28e3db',218),(.045,'#1388c3',170),(.28,'#06487d',95),
             (.80,'#072c55',100),(1,'#07979d',160)) if night else (
             (0,'#26b6db',218),(.028,'#67e1eb',148),(.13,'#edffff',116),
             (.36,'#bff4fc',44),(.62,'#24acdc',120),(.80,'#036aa0',200),
             (.94,'#087dad',213),(1,'#87daed',74))
    for k, ink, opacity in stops:
        sea.setColorAt(k, tint(ink,opacity))
    ocean.below(p,w,h,crest,sea)
    p.strokePath(crest, ocean.stroke('#ffffff', 3.2))
    p.strokePath(crest.translated(0,1.9), ocean.stroke('#369fc3', 1.2))
    p.save()
    p.setClipRect(QRectF(0,y+5,w,h-y-5),Qt.IntersectClip)
    rng = Random(702)
    for i in range(14):
        x = (i+rng.random())*w/12
        width = rng.uniform(.012,.061)*w
        length = (h-y)*rng.uniform(.38,.92)
        dx = length*(x/w-.714)*.62
        beam = QPainterPath()
        beam.addPolygon(ocean.poly((x,y),(x+width,y),(x+width*1.6+dx,y+length),
                                   (x+dx-width*.5,y+length)))
        light = QLinearGradient(0,y,0,y+length)
        # 主要水色由原生底色承载，光束不再用亮白覆盖文字。
        light.setColorAt(0,tint('#51b1e5' if night else '#e1ffff',
                                rng.uniform(70,172) if night else rng.uniform(42,110)))
        light.setColorAt(1,tint('white',0))
        p.fillPath(beam, light)
    for j in range(3):
        ripple = ocean.wave(w+52,3,74+j*19).translated(-j*21,y+7+6*j)
        p.strokePath(ripple, ocean.stroke(tint('#ffffff', 165-35*j), 1.2))
    # 细小的折光碎片集中在日光下，正文中的气泡疏而淡。
    for _ in range(int(w/11)):
        x = rng.uniform(0,w)
        dy = rng.random()**2 * min(112,h*.17)
        p.setPen(ocean.stroke(tint('white',rng.uniform(60,160)), rng.uniform(.7,2.1)))
        ocean.line(p,x,y+dy,x+rng.uniform(2,19),y+dy)
    # 两簇透过涟漪的弧形折光，错开接缝以免水下出现整齐的网格。
    p.setBrush(Qt.NoBrush)
    for offset in (.19, .78):
        for row in range(4):
            x = w*offset - 147 + rng.uniform(-30,30)
            base = y + 19 + row*16
            for _ in range(7):
                length = rng.uniform(22,62)
                dy = rng.uniform(-9,10)
                p.setPen(ocean.stroke(tint('white',115-row*19),rng.uniform(.9,2.2)))
                ocean.curve(p,x,base,x+length*.26,base+dy-6,x+length*.7,base-6,x+length,base+dy)
                x,base = x+length,base+dy
    groups = max(7,round(w/76))
    for i in range(groups):
        x = (i+rng.uniform(.12,.88))*w/groups
        base = rng.uniform(y+52,h-38)
        size = rng.uniform(3,7) if .2*w < x < .8*w else rng.uniform(4,10)
        for j in range(rng.randint(2,4)):
            ocean.bubble(p,x+sin(j*2)*size,base-j*size*2.4,size/(j+1))
    p.restore()


def _seafloor(p, w, h, theme, night):
    # 沙洲只在两角抬高，中央保留输入栏和底部状态文字。
    scale = min(1.25, h/780, w/1040)
    rng = Random(334)
    for side in (1,-1):
        p.save()
        p.translate(0 if side==1 else w, h)
        p.scale(side*scale, scale)
        for x,y,r in ((24,-25,67),(84,-22,53),(139,-3,40),(212,6,34)):
            p.setPen(Qt.NoPen)
            p.setBrush(tint('#328ba1', 90))
            p.drawEllipse(P(x,y),r,r*.48)
        for x,size,ink in ((6,4,'#258b9c'), (25,2.9,'#26aa98'), (98,1.5,'#278fab'),
                           (116,1.2,'#50bba7'), (167,.95,'#278c9d')):
            ocean.fronds(p,x,-25+x*.08,size*(1 if side==1 else .84),ink,1)
        p.setBrush(Qt.NoBrush)
        p.translate(60 if side<0 else 69,-24)
        p.scale(1,1 if side<0 else .72)
        for ink,width in (('#e76557',6),('#ffac76',2.8)):
            p.setPen(ocean.stroke(ink,width))
            for points in ((0,0,-8,-26,4,-48,-3,-84), (-2,-20,-25,-26,-18,-35,-25,-50),
                           (-18,-32,-33,-36,-31,-41,-34,-44), (-1,-43,21,-51,9,-55,19,-68),
                           (-1,-54,-19,-58,-11,-64,-15,-73),(11,-54,25,-53,25,-61,27,-62)):
                ocean.curve(p,*points)
        p.restore()

    bed = QPainterPath(P(-1,h-41*scale))
    bed.cubicTo(w*.11,h-40*scale,w*.14,h-7,w*.34,h-8)
    bed.cubicTo(w*.54,h-4,w*.60,h-12,w*.75,h-8)
    bed.cubicTo(w*.85,h-8,w*.91,h-44*scale,w+1,h-37*scale)
    sand = QLinearGradient(0,h-38*scale,0,h)
    sand.setColorAt(0, tint('#427891' if night else '#fff9da', 201))
    sand.setColorAt(1, tint('#153559' if night else theme['sand'], 213))
    p.save()
    p.setOpacity(1.)
    p.setCompositionMode(QPainter.CompositionMode_Source)
    ocean.below(p,w,h,bed,sand)
    p.restore()
    p.strokePath(bed,ocean.stroke('#71ddea' if night else '#fffef1',2.4))
    for side in (1,-1):
        p.save()
        p.translate(0 if side==1 else w,h)
        p.scale(side*scale,scale)
        for _ in range(40):
            x=rng.uniform(2,218)
            ocean.disk(p,x,-rng.uniform(1,max(4,31-x*.12)),rng.uniform(.5,1.7),tint('#c48856',139))
        ocean.star(p,111,-12,9,ocean.CORAL)
        ocean.disk(p,111,-12,2,'#ffcf87')
        ocean.icon(p,'coin',P(40,-13),15,'#b3784e')
        p.restore()


def render_ocean(w,h,night=False):
    image = QImage(w,h,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        surface = min(76,max(52,h*.07))
        _surface(p,w,surface,night)
        _water(p,w,h,surface,night)
        # 一次限亮同时约束重叠的水纹、气泡和光束，避免原生文本被洗白。
        mask = QLinearGradient(0,0,0,h)
        level = surface/h
        for stop, alpha in ((0,91),(level*.46,78),(level,165),(level+.07,69),
                            (.54,68),(.82,52),(.95,58),(1,55)):
            mask.setColorAt(stop,QColor(0,0,0,alpha))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(image.rect(),mask)
        # 独立合成礁石，保留珊瑚的暖色，不加深输入框下方的水色。
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setOpacity(.68)
        _seafloor(p,w,h,hud_theme('ocean'),night)
        p.setOpacity(1.)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        # 左侧工具和设置附近的光效平滑渐隐，避免形成矩形色块。
        for y in (surface, h-29):
            p.save()
            p.translate(105,y)
            p.scale(min(330,w*.4),64)
            soften = QRadialGradient(P(),1)
            soften.setColorAt(0, QColor(0,0,0,75))
            soften.setColorAt(1, Qt.black)
            p.fillRect(QRectF(-1,-1,2,2),soften)
            p.restore()
    return image


def _fish(p, x, y, size, ink, beat):
    # 尾鳍与胸鳍分别摆动，鱼身沿游动方向轻微倾斜。
    p.save()
    p.translate(x,y)
    p.scale(size,size)
    p.rotate(4*sin(beat))
    p.setPen(ocean.stroke(ocean.NAVY, 1.15))
    p.setBrush(QColor(ink))
    tail = -18 - 2*sin(beat)
    p.drawPolygon(ocean.poly((-9,0),(tail,-7),(tail+1.6,0),(tail,7)))
    p.drawPolygon(ocean.poly((-6,-4),(-3,-10),(5,-5)))
    body = QPainterPath(P(-11,0))
    body.cubicTo(-4,-10,10,-10,13,0)
    body.cubicTo(10,10,-4,10,-11,0)
    p.drawPath(body)
    p.setBrush(Qt.NoBrush)
    p.setPen(ocean.stroke('#fff4d9',3.1))
    ocean.curve(p,2,-6,0,-2,1,3,3,6)
    p.setPen(ocean.stroke(ocean.NAVY,1))
    p.setBrush(QColor('#ffcf60'))
    p.drawPolygon(ocean.poly((1,1),(-5,2+2*sin(beat+.6)),(-2,4)))
    ocean.disk(p,7,-1.2,2.3,'#ffffff')
    ocean.disk(p,7.5,-1.2,1.5,ocean.NAVY)
    p.restore()


def paint_school(p, phase, rightward):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    if not rightward:
        p.translate(128,0)
        p.scale(-1,1)
    beat = phase*14*pi
    _fish(p,94,36+4*sin(beat/4),1.16,'#ff8944',beat)
    _fish(p,56,53+3*sin(beat/4+.8),.83,'#20b9ba',beat+1.6)
    _fish(p,31,25+3*sin(beat/3),.68,'#ffb236',beat+.7)
    for i in range(3):
        u = (phase*3+i/3)%1
        ocean.bubble(p,116+4*sin(u*8)-30*u,34-u*30,1.7+u*1.5,sin(pi*u))
    p.restore()


class _School(Decoration):
    def __init__(self):
        super().__init__()
        self.rng = Random()
        self.timeline = QTimeLine(9000,self)
        self.timeline.setUpdateInterval(50)
        self.timeline.setEasingCurve(QEasingCurve.Linear)
        self.timeline.valueChanged.connect(self._advance)
        self.timeline.finished.connect(self.hide)
        self.next_at = time.monotonic()+2

    def stop(self):
        self.timeline.stop()
        self.hide()

    def _area(self, phase):
        # 让鱼群沿缓弧入场，在阅读区边缘淡出。
        w, h = self.host_area.width(), self.host_area.height()
        x = 6+phase*(w-140)*.51
        if not self.rightward:
            x = w-128-x
        y = h*self.depth + min(30,h*.05)*sin(phase*2*pi)
        return QRect(self.host_area.x()+round(x),self.host_area.y()+round(y)-36,128,72)

    def _advance(self, phase):
        self.move(self._area(phase).topLeft())
        self.setWindowOpacity(min(1.,phase*7,(1-phase)*4)*(.55-.36*phase))
        self.update()

    def sync(self, frame):
        now = time.monotonic()
        self.host_area = frame.geometry()
        if not self.isVisible():
            if now < self.next_at:
                return
            self.rightward = self.rng.choice((True,False))
            self.depth = self.rng.uniform(.32,.68)
            self.timeline.setDuration(min(14000,max(5400,round(self.host_area.width()*6.8))))
            self.next_at = now+self.timeline.duration()/1000+self.rng.uniform(16,32)
            self.setWindowOpacity(0)
            self.timeline.start()
        self.follow(self._area(self.timeline.currentValue()),int(frame.winId()))

    def paintEvent(self,event):
        with QPainter(self) as p:
            paint_school(p,self.timeline.currentValue(),self.rightward)


class OceanFrame(CachedScene):
    def __init__(self):
        super().__init__('astra-sea')
        self.school = _School()
        self.water = self.water_key = None
        self.night = False

    def pause_motion(self):
        self.school.stop()

    def suspend(self):
        self.pause_motion()
        self.hide()

    def dispose(self):
        self.suspend()
        self.renderer.shutdown(wait=True, cancel_futures=True)
        self.school.deleteLater()
        self.deleteLater()

    def sync(self, bounds, host, motion, night=False):
        if bounds is None or bounds.width()<460 or bounds.height()<320:
            self.suspend()
            return
        self.night = night
        self.follow(bounds,host)
        self._sync_water()
        if self.water is not None and motion and motion_allowed():
            interval = SCENE_TIMING[self.quality][2]
            if self.school.timeline.updateInterval() != interval:
                self.school.timeline.setUpdateInterval(interval)
            self.school.sync(self)
        else:
            self.school.stop()

    def _sync_water(self):
        key = (self.width(),self.height(),self.night)
        result = self.request_image(key,self.water_key,render_ocean)
        if result is not None:
            self.water,self.water_key = result,key
            self.update()

    def paintEvent(self,event):
        self.paint_cached(self.water)

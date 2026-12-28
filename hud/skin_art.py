"""Theme-specific painting inside the HUD's existing logical rectangles."""
from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainterPath, QPen, QPolygonF


def dialog_edge(theme, default=''):
    return {
        'pop': 'border:2px solid #161822;border-radius:10px;',
        'chamfer': 'border:1px solid #24738a;border-radius:4px;',
        'industrial': 'border:1px solid #222730;border-radius:4px;',
    }.get(theme.get('shell'), default)


def tint(ink, alpha):
    color = QColor(ink)
    color.setAlpha(alpha)
    return color


def cut_box(rect, cut):
    x, y, r, b = rect.getCoords()
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(a, c) for a, c in (
        (x+cut,y), (r-cut,y), (r,y+cut), (r,b-cut),
        (r-cut,b), (x+cut,b), (x,b-cut), (x,y+cut))]))
    path.closeSubpath()
    return path


def shell(p, w, h, radius, t):
    p.save()
    style = t['shell']
    pill = radius == h/2
    r = {'pixel': 6, 'industrial': 4, 'sumi': 7, 'frost': 12, 'jade': 19,
         'paper': 10, 'pop': 12}.get(style, radius)
    if pill:
        r = 7 if style in ('pixel','industrial') else h/2
    pen = {'pixel': 2, 'industrial': 1.5, 'pop': 2, 'paper': 1.2}.get(style, 1)
    inset = pen/2 + .2
    rect = QRectF(inset, inset, w-2*inset, h-2*inset)
    if style == 'pop':
        rect.adjust(0, 0, -2.4, -2.4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t['border']))
        p.drawRoundedRect(rect.translated(2.4, 2.4), r, r)
    if style == 'chamfer':
        cut = min(10, h*.32) if pill else 11
        path = cut_box(rect, cut)
    else:
        path = QPainterPath()
        path.addRoundedRect(rect, r, r)
    grad = QLinearGradient(0, 0, 0, h)
    alpha = t['surface_alpha']
    grad.setColorAt(0, tint(t['surface'], alpha))
    grad.setColorAt(1, tint(t['bg'], min(255,alpha+14)))
    p.fillPath(path, grad)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(tint(t['border'], t['border_alpha']),pen))
    p.drawPath(path)
    p.setClipPath(path, Qt.IntersectClip)
    if style == 'chamfer':
        p.setPen(QPen(QColor(t['accent']), 2))
        for x, dx in ((inset,1),(w-inset,-1)):
            for y, dy in ((inset,1),(h-inset,-1)):
                p.drawLine(QPointF(x+dx*cut,y),QPointF(x,y+dy*cut))
    elif style in ('glass','jade','frost'):
        shine = QLinearGradient(0, 0, 0, 30)
        shine.setColorAt(0, tint('#ffffff', 64 if t['dark'] else 240))
        shine.setColorAt(1, tint('#ffffff', 0))
        p.setPen(QPen(shine, 2.6))
        p.drawPath(path)
        if style == 'jade':
            p.setPen(QPen(tint(t['accent'], 52), 1))
            p.drawRoundedRect(rect.adjusted(3,3,-3,-3),r-2,r-2)
    elif style == 'sumi':
        p.setPen(QPen(tint(t['accent'], 92), 1))
        p.drawRoundedRect(rect.adjusted(2,2,-2,-2),r-1,r-1)
    elif style == 'paper' and not pill:
        p.setPen(QPen(tint(t['border'],180), .9))
        p.drawRoundedRect(rect.adjusted(4,4,-4,-4),r-3,r-3)
    elif style in ('pixel','industrial'):
        pixel = style == 'pixel'
        p.setPen(QPen(tint(t['green'] if pixel else '#ffffff', 120), 1.3))
        p.drawRoundedRect(rect.adjusted(2,2,-2,-2),r-1,r-1)
        if not pill:
            for x in (8, w-8):
                for y in (8, h-8):
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(t['muted']))
                    if pixel:
                        p.drawRect(QRectF(x-1.5,y-1.5,3,3))
                    else:
                        p.drawEllipse(QPointF(x,y), 2.2, 2.2)
                        p.setPen(QPen(QColor(t['surface']), .9))
                        p.drawLine(QPointF(x-1,y+1), QPointF(x+1,y-1))
    elif style == 'pop' and not pill:
        p.setPen(QPen(tint(t['accent'], 38), 1.5, Qt.SolidLine, Qt.RoundCap))
        p.drawPoints(dot_grid(round(w)))
    p.restore()


@lru_cache(maxsize=8)
def dot_grid(w):
    return QPolygonF([QPointF(x,y) for x in range(8,w-5,7) for y in range(7,30,7)])


def tile(p, box, t, fill, edge=None, *, primary=False):
    p.save()
    style = t['tile_style']
    r = {'jade':13, 'frost':7, 'keycap':4, 'sticker':7, 'pixel_well':3}.get(style,9)
    rect = QRectF(box)
    p.setBrush(fill)
    p.setPen(Qt.NoPen)
    if style == 'sticker':
        rect.adjust(.6,.6,-2.6,-2.6)
        p.setBrush(QColor(t['border']))
        p.drawRoundedRect(rect.translated(2,2),r,r)
        p.setBrush(fill)
        p.setPen(QPen(edge or QColor(t['border']),1.5))
    elif style in ('sumi','ruled'):
        p.fillRect(rect, fill if style=='ruled' or edge else tint(fill, 88))
        p.setPen(QPen(edge or tint(t['accent'], 94), 1))
        p.drawLine(rect.topLeft(),rect.topRight())
        p.drawLine(rect.bottomLeft(),rect.bottomRight())
        if primary and style == 'sumi':
            p.fillRect(QRectF(rect.left(),rect.top(),3,rect.height()),QColor('#bb5642'))
        p.restore()
        return
    elif style == 'bracket':
        path = QPainterPath(rect.topLeft())
        path.lineTo(rect.topRight()-QPointF(6,0))
        path.lineTo(rect.topRight()+QPointF(0,6))
        path.lineTo(rect.bottomRight())
        path.lineTo(rect.bottomLeft())
        path.closeSubpath()
        p.setPen(QPen(edge or tint(t['accent'],65),1))
        p.drawPath(path)
        p.fillRect(QRectF(rect.left(),rect.top(),2.4,rect.height()),QColor(t['accent' if primary else 'green']))
        p.restore()
        return
    elif style in ('keycap','pixel_well','jade','frost'):
        p.setPen(QPen(edge or tint(t['accent' if style == 'jade' else 'muted'],65),1))
    elif edge:
        p.setPen(QPen(edge,1))
    p.drawRoundedRect(rect,r,r)
    if style in ('pixel_well','keycap','jade'):
        pixel = style == 'pixel_well'
        p.setPen(QPen(tint('#081912' if pixel else '#ffffff',160),1.5))
        p.drawLine(rect.topLeft()+QPointF(r,1),rect.topRight()+QPointF(-r,1))
        p.setPen(QPen(tint(t['green'] if pixel else t['muted'],110),1.4))
        p.drawLine(rect.bottomLeft()+QPointF(r,-.5),rect.bottomRight()+QPointF(-r,-.5))
    p.restore()


FAMILIES = {
    'song': ['Cambria','SimSun'], 'serif': ['Georgia','Cambria'], 'heavy': ['Segoe UI Black','Arial Black'],
    'din': ['Bahnschrift','Consolas'], 'rounded': ['Segoe UI Variable Display','Segoe UI'],
    'pixel': ['Consolas'], 'seven_seg': ['Consolas'],
}


def number_font(style, size, text, width, *, bold=True):
    f = QFont()
    f.setFamilies(FAMILIES.get(style, ['Segoe UI Variable Display']) + ['Segoe UI', 'Microsoft YaHei UI'])
    if bold:
        f.setWeight(QFont.Bold if style in ('serif','heavy','song') else QFont.DemiBold)
    f.setLetterSpacing(QFont.PercentageSpacing, 97 if style == 'din' else 99)
    f.setPixelSize(size)
    while f.pixelSize()>9 and QFontMetricsF(f).horizontalAdvance(text)>width:
        f.setPixelSize(f.pixelSize()-1)
    return f


# Segments run clockwise from the top. The last stroke is the centre bar.
MASKS = dict(zip('0123456789-', (63,6,91,79,102,109,125,7,127,111,64)))
STROKES = ((1,0,9,0),(10,1,10,9),(10,11,10,19),(1,20,9,20),
           (0,11,0,19),(0,1,0,9),(1,10,9,10))


def use_segments(theme, speed):
    return theme['digit_style'] == 'seven_seg' and speed and all(ch == '.' or ch in MASKS for ch in speed)


def seven_segment(p, rect, text, ink, *, right=False):
    p.save()
    width = sum(5 if ch=='.' else 15 for ch in text)
    scale = min(rect.height()/23, rect.width()/width)
    p.translate(rect.right()-width*scale if right else rect.left(), rect.center().y()-10*scale)
    p.scale(scale,scale)
    p.translate(3,0)
    p.shear(-.09,0)
    for ch in text:
        if ch == '.':
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ink))
            p.drawEllipse(QPointF(0,19.7),1.35,1.35)
            p.translate(5,0)
            continue
        mask = MASKS[ch]
        for i,(x,y,u,v) in enumerate(STROKES):
            color = QColor(ink) if mask & (1<<i) else tint(ink,24)
            p.setPen(QPen(color,2,Qt.SolidLine,Qt.FlatCap))
            p.drawLine(QPointF(x,y),QPointF(u,v))
        p.translate(15,0)
    p.restore()

def plot(p, runs, selected, top, bottom, color, t):
    style = t['chart_style']
    ink = QColor(color)
    paper = QColor(t['surface'])
    if runs and style in ('radar','ink','impulse'):
        p.setPen(QPen(tint(t['muted'],82), 1, Qt.DashLine if style=='radar' else Qt.DotLine))
        for frac in ((.33,.67) if style=='radar' else (1,)):
            y = top+(bottom-top)*frac
            p.drawLine(QPointF(runs[0][0][1].x(), y),QPointF(runs[-1][-1][1].x(), y))
    fade = QLinearGradient(0,top,0,bottom)
    fade.setColorAt(0,tint(ink,65 if style=='glaze' else 34))
    fade.setColorAt(1,tint(ink,4))
    for run in runs:
        line = QPainterPath(run[0][1])
        for (_,a),(_,b) in zip(run,run[1:]):
            if style == 'step':
                line.lineTo(b.x(),a.y())
                line.lineTo(b)
            elif style in ('radar','line','impulse'):
                line.lineTo(b)
            else:
                mid = (a.x()+b.x())/2
                line.cubicTo(mid,a.y(),mid,b.y(),b.x(),b.y())
        if style=='impulse':
            p.setPen(QPen(tint(t['accent'],138),2.2))
            for _,dot in run:
                p.drawLine(QPointF(dot.x(),bottom+2),dot)
        elif style not in ('ink','brush','line'):
            area = QPainterPath(line)
            area.lineTo(run[-1][1].x(),bottom)
            area.lineTo(run[0][1].x(),bottom)
            area.closeSubpath()
            p.fillPath(area,fade)
        p.setBrush(Qt.NoBrush)
        if style=='pop':
            p.setPen(QPen(QColor(t['border']),4))
            p.drawPath(line)
        p.setPen(QPen(ink,1.6 if style in ('ink','line','impulse') else 2.1))
        p.drawPath(line)
        for idx,dot in run:
            focus = idx==selected
            radius = 3.8 if focus else 2
            hollow = focus or style in ('ink','line','glaze')
            p.setPen(QPen(ink,1.8) if hollow else Qt.NoPen)
            p.setBrush(paper if hollow else ink)
            if style=='radar':
                p.drawPolygon(QPolygonF([dot+QPointF(x,y)*radius for x,y in ((0,-1),(1,0),(0,1),(-1,0))]))
            elif style=='step':
                p.drawRect(QRectF(dot.x()-radius,dot.y()-radius,radius*2,radius*2))
            else:
                if style=='pop':
                    p.setPen(QPen(QColor(t['border']),1.6))
                    p.setBrush(ink if focus else QColor('#ffffff'))
                    radius = 4.1 if focus else 2.9
                p.drawEllipse(dot,radius,radius)


def quota_bar(p, x, y, width, remaining, color, segments, t):
    # Keep five or seven time divisions. Clip the last cell to the actual percentage.
    style = t['gauge_style']
    fraction = max(0, min(1, (remaining or 0)/100))
    track = QColor(t['track'])
    ink = QColor(color)
    cells = {'skew':3, 'bricks':2, 'vu':4}.get(style)
    p.setPen(Qt.NoPen)
    if cells:
        n = cells*segments
        stride = width/n
        for i in range(n):
            left = x+i*stride
            rect = QRectF(left,y,stride-(3 if (i+1)%cells==0 else 1.3),5.5)
            shape = QPainterPath()
            if style=='skew':
                shape.moveTo(rect.topLeft()+QPointF(2,0))
                shape.lineTo(rect.topRight())
                shape.lineTo(rect.bottomRight()-QPointF(2,0))
                shape.lineTo(rect.bottomLeft())
                shape.closeSubpath()
            elif style=='vu':
                rect.setWidth(3)
                if i%cells==0:
                    rect.adjust(0,-2,0,1)
                shape.addRect(rect)
            else:
                shape.addRect(rect)
            p.fillPath(shape,track)
            fill = n*fraction-i
            if fill >= 1:
                p.fillPath(shape,ink)
            elif fill>0:
                p.save()
                p.setClipRect(QRectF(left,y-2,rect.width()*fill,10),Qt.IntersectClip)
                p.fillPath(shape,ink)
                p.restore()
        return
    rect = QRectF(x,y,width,5.5)
    if style in ('double_rule','candy','jade'):
        p.setPen(QPen(QColor(t['border']) if style=='candy' else tint(t['accent'],125),
                      1.5 if style=='candy' else .9))
        p.setBrush(Qt.NoBrush)
        radius = 1 if style=='double_rule' else 4
        p.drawRoundedRect(rect.adjusted(-1,-1,1,1),radius,radius)
        p.setPen(Qt.NoPen)
    radius = .6 if style in ('ink','double_rule') else 2.75
    p.setBrush(track)
    p.drawRoundedRect(rect,radius,radius)
    if fraction:
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(x,y,max(1,width*fraction),5.5),radius,radius)
    for tick in range(1,segments):
        pos = x+width*tick/segments
        cut = t['fg'] if tick/segments>fraction else t['surface']
        p.setPen(QPen(tint(cut,185),1.2))
        p.drawLine(QPointF(pos,y+.4),QPointF(pos,y+5.1))


def dial(p, box, percent, ticks, t):
    p.save()
    style = t['gauge_style']
    polygon = style in ('bricks','skew')
    center = box.center()
    radius = box.width()/2
    path = QPainterPath()
    if polygon:
        path = cut_box(box, radius*(.59 if style=='skew' else .32))
    else:
        path.addEllipse(box)
    p.setBrush(Qt.NoBrush)
    if style in ('jade','candy'):
        p.setPen(QPen(tint(t['border'],220 if style=='candy' else 94),1.3))
        p.drawEllipse(box.adjusted(-2,-2,2,2))
    weight = 1.7 if style in ('ink','double_rule') else 2.7
    p.setPen(QPen(QColor(t['track']),weight))
    p.drawPath(path)
    # Move the start from the top bevel to twelve o'clock; use perimeter, not angle.
    remaining = (percent or 0)*ticks/100
    if polygon:
        offset = (radius - radius*(.59 if style=='skew' else .32))/path.length()
    for i in range(ticks):
        fill = min(1,remaining-i)
        if fill<=0:
            break
        p.setPen(QPen(QColor(t['green']),weight,Qt.SolidLine,Qt.FlatCap))
        if polygon:
            gap = .85/path.length()
            start = i/ticks+gap
            p.drawPath(path.trimmed(start,start+(1/ticks-2*gap)*fill,offset))
        else:
            gap = math.degrees(1.7/radius)
            p.drawArc(box,round((90-i*360/ticks-gap/2)*16),-round((360/ticks-gap)*fill*16))
    if not polygon:
        for i in range(ticks):
            angle = math.tau*i/ticks
            direction = QPointF(math.sin(angle), -math.cos(angle))
            p.setPen(QPen(QColor(t['surface']),1.7,Qt.SolidLine,Qt.FlatCap))
            p.drawLine(center+direction*(radius-2.3),center+direction*(radius+2.3))
            p.setPen(QPen(QColor(t['fg']),1.25))
            p.drawLine(center+direction*(radius+1.6),center+direction*(radius+3.2))
        p.translate(center)
        p.setPen(QPen(QColor(t['muted']),2.3,Qt.SolidLine,Qt.RoundCap))
        if style=='capsule':
            for sign in (-1,1):
                p.drawLine(QPointF(sign*10,-radius-1),QPointF(sign*14,-radius+2))
        elif style=='double_rule':
            p.drawLine(QPointF(-2.5,-radius-3),QPointF(2.5,-radius-3))
        elif style=='vu':
            for _ in range(4):
                p.drawLine(QPointF(0,-radius+3),QPointF(0,-radius+1))
                p.rotate(90)
    p.restore()

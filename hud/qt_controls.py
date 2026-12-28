"""浮窗副界面的共用控件，不启动独立刷新任务。"""
from html import escape
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QToolButton, QToolTip, QWidget)
from transparent import contrast
import skin_ocean as ocean
import skin_cosmos as cosmos
import skin_forest as forest


def control_radius(t, default=6):
    return {'star_pill': 6, 'pebble': 12, 'step': 0, 'cut': 2, 'rect': 1, 'stamp': 1, 'sticker': 5}.get(t['chip_style'], default)


def button_ink(color):
    return '#111317' if contrast(color, '#111317') >= contrast(color, '#ffffff') else '#ffffff'


def swatch_icon(color, other=None):
    # 直接画双色预览，不写临时图标文件。
    image = QPixmap(36, 36)
    image.setDevicePixelRatio(2)
    image.fill(Qt.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(1, 1, 16, 16))
        if other:
            p.setBrush(QColor(other))
            p.drawPie(QRectF(1, 1, 16, 16), -90*16, 180*16)
        p.setBrush(Qt.NoBrush)
        p.setPen(QColor(128, 128, 128, 130))
        p.drawEllipse(QRectF(1, 1, 16, 16))
    return QIcon(image)


class ThemeCheckBox(QCheckBox):
    """沿用标准复选框的键盘、点击和无障碍行为。"""
    def paintEvent(self, event):
        t = self.window().hud._active_theme()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing,t['shell']!='forest')
            if not self.isEnabled():
                p.setOpacity(.65)
            cy = self.height()/2
            color = t['accent'] if self.isChecked() or self.underMouse() else t['muted']
            p.setPen(QPen(QColor(color), 1))
            p.setBrush(QColor(color) if self.isChecked() else Qt.NoBrush)
            radius = 4 if t['shell']=='cosmos' else control_radius(t, 3)
            if t['shell']=='ocean' and not self.isChecked():
                ocean.bubble(p,9,cy,7)
            else:
                p.drawRoundedRect(QRectF(2, cy-7, 14, 14), radius, radius)
            if self.isChecked():
                p.setPen(QPen(QColor(button_ink(color)), 1.8, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(5, cy), QPointF(8, cy+3))
                p.drawLine(QPointF(8, cy+3), QPointF(13, cy-3))
            if self.hasFocus():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(t['accent']), 1, Qt.DotLine))
                p.drawRoundedRect(QRectF(.5, cy-9, 17, 18), 4, 4)
            rect = self.rect().adjusted(21, 0, 0, 0)
            p.setPen(QColor(t['fg']))
            p.drawText(rect, Qt.AlignVCenter, self.fontMetrics().elidedText(self.text(), Qt.ElideRight, rect.width()))


def chevron(widget, up=False):
    x, y = widget.width()-14, widget.height()/2
    dy = -2 if up else 2
    with QPainter(widget) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(widget.palette().windowText().color(), 1.45, Qt.SolidLine, Qt.RoundCap))
        for dx in (-4, 4):
            p.drawLine(QPointF(x+dx, y-dy), QPointF(x, y+dy))


class ChoiceBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        chevron(self)


class Disclosure(QPushButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        chevron(self, self.isChecked())


class Summary(QLabel):
    """让布局分配整行剩余宽度，原文供辅助功能和悬停读取。"""
    def __init__(self):
        super().__init__()
        self.setObjectName('sub')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setTextFormat(Qt.PlainText)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setPen(self.palette().windowText().color())
            text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
            p.drawText(self.rect(), Qt.AlignVCenter, text)


class TabButton(QPushButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.property('forest') and self.isChecked():
            with QPainter(self) as p:
                for x in range(2,self.width()-3,6):
                    forest.px(p,x,self.height()-2,4,2,forest.LEAF)
        if self.property('cosmos') and self.isChecked():
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                for x in (4,self.width()-4):
                    cosmos.star(p,QPointF(x,self.height()-3),3,cosmos.ICE)
        if self.property('ocean') and self.isChecked():
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.strokePath(ocean.wave(self.width(), 1.1, 21).translated(0,self.height()-2.4),
                             ocean.stroke(ocean.BLUE,1.8))


class HelpDot(QToolButton):
    def __init__(self, text, title='说明'):
        super().__init__()
        self.setObjectName('help')
        self.setText('?')
        self.setToolTip(text)
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.WhatsThisCursor)
        self.setFixedSize(18, 18)
        self.clicked.connect(self.show_help)

    def paintEvent(self,event):
        if self.property('forest'):
            with QPainter(self) as p:
                forest.stepped(p,QRectF(0,0,18,18),forest.GOLD if self.underMouse() or self.hasFocus() else '#45945c',3)
                forest.stepped(p,QRectF(1,1,16,16),'#143321',2)
                p.setPen(QColor(forest.GOLD))
                p.drawText(self.rect(),Qt.AlignCenter,'?')
            return
        if self.property('ocean'):
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                ocean.drop(p,QPointF(9,9),18,ocean.BLUE,'?')
            return
        super().paintEvent(event)

    def explain(self, ui, text):
        self.setProperty('uiToolTip', text)
        self.setToolTip(ui(text))

    def show_help(self):
        body = escape(self.toolTip()).replace('\n', '<br>')
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height()+3)),
                          f'<table width="292"><tr><td>{body}</td></tr></table>', self)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            self.show_help()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.show_help()
            return
        super().keyPressEvent(event)


class Switch(QAbstractButton):
    def __init__(self, hud, title, action):
        super().__init__()
        self.theme = hud._active_theme
        self.setAccessibleName(title)
        self.setCheckable(True)
        self.setFixedSize(40, 28)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(action)

    def paintEvent(self, event):
        t = self.theme()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing,t['shell']!='forest')
            if not self.isEnabled():
                p.setOpacity(.5)
            radius = control_radius(t, 9)
            if self.hasFocus() or self.underMouse():
                p.setPen(QPen(QColor(t['accent']), 1))
                p.drawRoundedRect(QRectF(1, 3, 38, 22), radius+2, radius+2)
            p.setPen(Qt.NoPen)
            if t['shell']=='forest':
                forest.stepped(p,QRectF(2,4,36,20),t['ink'],3)
                forest.stepped(p,QRectF(4,6,32,16),t['dim'],2)
                if self.isChecked():
                    forest.px(p,21,7,14,14,t['border'])
                    forest.px(p,23,9,10,10,t['accent'])
                    forest.firefly(p,28,14)
                else:
                    forest.px(p,5,7,14,14,t['muted'])
                return
            if t['shell']=='cosmos':
                p.setBrush(QColor(t['green'] if self.isChecked() else t['track']))
                p.drawRoundedRect(QRectF(3,5,34,18),9,9)
                center=QPointF(28 if self.isChecked() else 12,14)
                cosmos.disk(p,center,7,t['bg'])
                cosmos.star(p,center,5,t['fg'])
                return
            p.setBrush(QColor(t['accent'] if self.isChecked() else t['track'] if t['shell']=='ocean' else t['dim']))
            p.drawRoundedRect(QRectF(3, 5, 34, 18), radius, radius)
            if t['shell']=='ocean':
                ocean.lifebuoy(p,QPointF(28 if self.isChecked() else 12,14),15)
                return
            p.setPen(QPen(QColor(0, 0, 0, 46), 1))
            p.setBrush(QColor(button_ink(t['accent']) if self.isChecked() else '#ffffff'))
            p.drawRoundedRect(QRectF(21 if self.isChecked() else 5, 7, 14, 14), radius, radius)


def setting_row(title, control, help_text=''):
    row = QHBoxLayout()
    row.setSpacing(7)
    row.addWidget(QLabel(title))
    if help_text:
        row.addWidget(HelpDot(help_text, title))
    row.addStretch()
    row.addWidget(control)
    return row


class _Canopy(QWidget):
    """A non-interactive top trim above the dialog's scroll area."""
    def __init__(self, dialog):
        super().__init__(dialog)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        dialog.installEventFilter(self)
        self.resize(dialog.width(),9)

    def eventFilter(self, obj, event):
        if event.type()==QEvent.Resize:
            self.resize(obj.width(),9)
        return False

    def paintEvent(self,event):
        with QPainter(self) as p:
            forest.canopy(p,self.width(),compact=True,shift=-2)


def apply_skin_controls(dialog,t):
    is_forest = t['shell']=='forest'
    trim = getattr(dialog, '_forest_trim', None)
    if is_forest and trim is None:
        trim = dialog._forest_trim = _Canopy(dialog)
    if trim is not None:
        trim.setVisible(is_forest)
        trim.raise_()
    for widget in (*dialog.findChildren(HelpDot),*dialog.findChildren(TabButton)):
        for name in ('forest','ocean','cosmos'):
            widget.setProperty(name,t['shell']==name)
        widget.update()


def control_styles(t):
    radius = control_radius(t)
    extra = ''
    if t['shell']=='forest':
        extra = """
        QPushButton, QComboBox, QSpinBox, QLineEdit {
            background:#143321; border:1px solid #4ea867; border-top-color:#78e88d;
            border-bottom-color:#08170e; border-radius:0px;}
        QPushButton#primary, QPushButton#done, QPushButton#save, QPushButton#install {
            background:#6ef087; color:#08170e; border:2px outset #45945c; border-radius:0px;}
        QPushButton#segment:checked {background:#2c5c3e; color:#eef9dc; border-color:#82f795;}
        QPushButton#tab:checked {color:#82f795; border-bottom-color:transparent;}
        QPushButton:hover, QComboBox:hover {border-color:#f6d56b;}
        """
    if t['shell']=='cosmos':
        extra = '''
        QPushButton, QComboBox {border-color:rgba(133,167,220,0.42)}
        QToolButton#help {border:1px solid #729ad4; color:#d1e1f9; border-radius:9px;}
        QPushButton#primary, QPushButton#done, QPushButton#save, QPushButton#install {color:#070a12;}
        '''
    if t['shell']=='ocean':
        extra = '''
        QDialog, QWidget#shell {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #dcf4ff,stop:0.10 #f2fafd,stop:1 #f2fafd);}
        QPushButton {border-color:rgba(11,111,168,0.35);}
        QPushButton#segment:checked {background:#d4ebf5;}
        QPushButton#tab:checked {border-bottom-color:transparent;}
        QPushButton#bubbleStep {border-radius:14px;background:#def3fc;border:1px solid #88bed4;}
        QPushButton#primary:pressed, QPushButton#done:pressed, QPushButton#save:pressed {background:#064c79;}
        '''
    c = QColor(t['accent'])
    ink = button_ink(t['accent'])
    tint = f'rgba({c.red()},{c.green()},{c.blue()},0.14)'
    return f"""
        QComboBox {{border:1px solid {t['dim']};border-radius:{radius}px;padding:5px 26px 5px 9px;}}
        QComboBox::drop-down {{border:none; width:22px; background:transparent;}}
        QComboBox::down-arrow {{image:none; width:0; height:0;}}
        QComboBox QAbstractItemView {{color:{t['fg']};background:{t['surface']};selection-color:{t['fg']};selection-background-color:{t['tile']};}}
        QPushButton#disclosure {{font-size:13px;font-weight:600;text-align:left;color:{t['fg']};
                                 border:0;background:transparent;padding:7px 6px;}}
        QPushButton#disclosure:hover, QPushButton#disclosure:focus {{background:{t['tile']};}}
        QToolTip {{background:{t['tooltip_bg']};color:#f2f3f5;border:1px solid {t['dim']};padding:6px 8px;}}
        QToolButton#help {{color:{t['muted']};background:transparent;border:1px solid {t['muted']};
                          border-radius:9px;font:600 11px 'Segoe UI';padding:0;}}
        QToolButton#help:hover, QToolButton#help:focus {{color:{t['accent']};border-color:{t['accent']}}}
        QCheckBox {{font:12px 'Microsoft YaHei UI';color:{t['fg']};spacing:5px;padding:3px 0;}}
        QCheckBox:disabled {{color:{t['muted']}}}
        QPushButton {{background:transparent;color:{t['fg']};border:1px solid {t['dim']};border-radius:{radius}px;
                      padding:5px 10px;min-height:16px;}}
        QPushButton:hover, QPushButton:focus {{border-color:{t['accent']}}}
        QPushButton#primary, QPushButton#done, QPushButton#save, QPushButton#install {{
            background:{t['accent']};border-color:{t['accent']};color:{ink};font-weight:600;padding:6px 16px;}}
        QPushButton#tab {{color:{t['muted']};background:transparent;border:0;border-radius:0;
                          border-bottom:2px solid transparent;padding:6px 3px;}}
        QPushButton#tab:!checked {{border-bottom:1px solid {t['dim']};padding-bottom:7px;}}
        QPushButton#tab:checked {{color:{t['accent']};border-bottom-color:{t['accent']};font-weight:600;}}
        QPushButton#tab:hover, QPushButton#tab:focus {{color:{t['fg']}}}
        QPushButton#link, QPushButton#limit {{color:{t['accent']};border:0;padding:3px 5px;background:transparent;}}
        QPushButton#link:hover, QPushButton#link:focus, QPushButton#limit:hover {{background:{tint}}}
        QPushButton#segment {{border-radius:{radius}px;padding:5px 6px;color:{t['muted']}}}
        QPushButton#segment:checked {{background:{tint};color:{t['accent']};border-color:{t['accent']}}}
        QPushButton#segment:focus, QPushButton#primary:focus {{border-color:{t['fg']}}}
        QPushButton:disabled, QPushButton#primary:disabled, QPushButton#save:disabled,
        QPushButton#link:disabled, QPushButton#segment:disabled, QPushButton#limit:disabled {{
            color:{t['faint']};border-color:{t['dim']};background:transparent;}}
        QPushButton#segment:checked:disabled {{color:{t['muted']};background:{tint};border-color:{t['muted']};}}
    """ + extra

"""浮窗副界面的共用控件，不启动独立刷新任务。"""
from html import escape
from PySide6.QtCore import QEvent, QPoint, Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QToolButton, QToolTip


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
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.5)
            if self.hasFocus() or self.underMouse():
                p.setPen(QPen(QColor(t['accent']), 1))
                p.drawRoundedRect(QRectF(1, 3, 38, 22), 11, 11)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t['accent'] if self.isChecked() else t['dim']))
            p.drawRoundedRect(QRectF(3, 5, 34, 18), 9, 9)
            p.setBrush(QColor(t['surface'] if self.isChecked() else t['fg']))
            p.drawEllipse(QRectF(21 if self.isChecked() else 5, 7, 14, 14))


def setting_row(title, control, help_text=''):
    row = QHBoxLayout()
    row.setSpacing(7)
    row.addWidget(QLabel(title))
    if help_text:
        row.addWidget(HelpDot(help_text, title))
    row.addStretch()
    row.addWidget(control)
    return row


def control_styles(t):
    c = QColor(t['accent'])
    ink = '#111317' if c.lightnessF() > .5 else '#ffffff'
    tint = f'rgba({c.red()},{c.green()},{c.blue()},0.14)'
    return f"""
        QToolTip {{background:{t['tooltip_bg']};color:#f2f3f5;border:1px solid {t['dim']};padding:6px 8px;}}
        QToolButton#help {{color:{t['muted']};background:transparent;border:1px solid {t['muted']};
                          border-radius:9px;font:600 11px 'Segoe UI';padding:0;}}
        QToolButton#help:hover, QToolButton#help:focus {{color:{t['accent']};border-color:{t['accent']}}}
        QCheckBox {{font:12px 'Microsoft YaHei UI';color:{t['fg']};spacing:5px;padding:3px 0;}}
        QCheckBox:disabled {{color:{t['muted']}}}
        QPushButton {{background:transparent;color:{t['fg']};border:1px solid {t['dim']};border-radius:6px;
                      padding:5px 10px;min-height:16px;}}
        QPushButton:hover, QPushButton:focus {{border-color:{t['accent']}}}
        QPushButton#primary, QPushButton#done, QPushButton#save, QPushButton#install {{
            background:{t['accent']};border-color:{t['accent']};color:{ink};font-weight:600;padding:6px 16px;}}
        QPushButton#tab {{color:{t['muted']};background:transparent;border:0;border-radius:0;
                          border-bottom:2px solid {t['dim']};padding:6px 3px;}}
        QPushButton#tab:checked {{color:{t['accent']};border-bottom-color:{t['accent']};font-weight:600;}}
        QPushButton#tab:hover, QPushButton#tab:focus {{color:{t['fg']}}}
        QPushButton#link, QPushButton#limit {{color:{t['accent']};border:0;padding:3px 5px;background:transparent;}}
        QPushButton#link:hover, QPushButton#link:focus, QPushButton#limit:hover {{background:{tint}}}
        QPushButton#segment {{padding:5px 6px;color:{t['muted']}}}
        QPushButton#segment:checked {{background:{tint};color:{t['accent']};border-color:{t['accent']}}}
        QPushButton#segment:focus, QPushButton#primary:focus {{border-color:{t['fg']}}}
        QPushButton:disabled, QPushButton#primary:disabled, QPushButton#save:disabled,
        QPushButton#link:disabled, QPushButton#segment:disabled, QPushButton#limit:disabled {{
            color:{t['faint']};border-color:{t['dim']};background:transparent;}}
    """

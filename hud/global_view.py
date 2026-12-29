"""Native click-through surfaces shared by Codex global views."""
import ctypes
from ctypes import wintypes
import os
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll
from transparent import background_color, rgb


# 手动导入与用户确认的本机切换共用同一套色值。
PALETTES = {
    'cosmos': dict(variant='dark', surface='#000003', ink='#FFFFFF', accent='#339CFF', contrast=60),
    'ocean': dict(variant='light', surface='#D5F7FC', ink='#0D2A3F', accent='#065C8C', contrast=45),
}


def theme_code(skin):
    colors = PALETTES[skin].copy()
    variant = colors.pop('variant')
    dark = variant == 'dark'
    colors.update(accentSource='custom', opaqueWindows=True,
                  fonts=dict(code=None, ui=None),
                  semanticColors=dict(diffAdded='#40C977', diffRemoved='#FA423E', skill='#AD7BF9')
                  if dark else dict(diffAdded='#008651', diffRemoved='#BA2623', skill='#7240BD'))
    return 'codex-theme-v1:' + json.dumps(dict(codeThemeId='codex', theme=colors, variant=variant),
                                           separators=(',', ':'))


def sample_surface(desktop, hwnd, bounds):
    # 多屏失焦时仍可采样。每个点都检查归属，跳过被其他窗口挡住的像素。
    x,y,w,h = (bounds[k] for k in ('x','y','width','height'))
    points = [(x+int(w*u), y+int(h*v)) for u,v in
              ((.27,.31),(.34,.67),(.43,.44),(.53,.58),(.63,.24),(.70,.49),(.76,.64))]
    return background_color(desktop.sample(points, {hwnd}, require_foreground=False))


def surface_matches(scene, color):
    """Compare the sampled background with the preset, including the scene's own tint."""
    if not color or scene not in PALETTES:
        return False
    r,g,b = (sample-target for sample,target in zip(rgb(color), rgb(PALETTES[scene]['surface'])))
    if scene == 'ocean':
        # 浅海水光叠加后，推荐底色的红通道实测下降约 14–15，白底则会偏高。
        return -20 <= r <= 10 and abs(g) <= 10 and abs(b) <= 10
    return max(abs(r),abs(g),abs(b)) <= 8


def surface_style(color, previous=None):
    # 相邻区间留出回差，滚动到代码块时不因轻微明暗变化来回闪烁。
    r,g,b = rgb(color)
    level = .213*r + .715*g + .072*b
    if previous == 'black' and level < 19:
        return previous
    if previous == 'gray' and 11 <= level < 96:
        return previous
    if previous == 'mid' and 75 <= level < 163:
        return previous
    if previous == 'light' and level >= 138:
        return previous
    if level < 15:
        return 'black'
    if level < 86:
        return 'gray'
    return 'mid' if level < 150 else 'light'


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


class Decoration(QWidget):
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

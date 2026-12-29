"""Native click-through surfaces shared by Codex global views."""
import ctypes
from ctypes import wintypes
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll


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

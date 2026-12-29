"""Native click-through surfaces shared by Codex global views."""
import ctypes
from ctypes import wintypes
import os
import re
import tomllib

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import QWidget

from native_window import configure_hwnd, windows_dll


def set_desktop_theme(path, mode):
    """Change only the desktop mode, leaving both palettes and all other settings intact."""
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig')
    config = tomllib.loads(text)
    desktop = config.setdefault('desktop', {})
    if not isinstance(desktop, dict) or mode not in ('light', 'dark'):
        raise ValueError('Invalid desktop theme')
    if desktop.get('appearanceTheme') == mode:
        return

    # 保留用户注释、换行和缩进。非常规 TOML 写法若无法安全定位，交给原生设置处理。
    header = re.search(r'(?m)^[ \t]*\[desktop\][ \t]*(?:#[^\r\n]*)?(?=\r?$)', text)
    newline = '\r\n' if '\r\n' in text else '\n'
    if 'appearanceTheme' in desktop:
        field = re.compile(r"""(?m)^[ \t]*appearanceTheme[ \t]*=[ \t]*(["'])([^"'\r\n]*)\1""")
        match = field.search(text, header.end()) if header else None
        if not match:
            raise ValueError('Cannot isolate desktop theme')
        updated = text[:match.start(2)] + mode + text[match.end(2):]
    else:
        key = f'appearanceTheme = "{mode}"'
        if header:
            end = header.end()
            updated = text[:end] + newline + key + text[end:]
        else:
            updated = text + newline + '[desktop]' + newline + key + newline
    desktop['appearanceTheme'] = mode
    if tomllib.loads(updated) != config:
        raise ValueError('Unrelated configuration change')

    # 写入同目录临时文件，再次检查并发修改后才提交。保留原文件的 BOM。
    data = updated.encode('utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8')
    target = QSaveFile(str(path))
    if not target.open(QIODevice.WriteOnly):
        raise OSError(target.errorString())
    if target.write(data) != len(data) or path.read_bytes() != raw:
        target.cancelWriting()
        raise OSError('Cannot safely update configuration')
    if not target.commit():
        raise OSError(target.errorString())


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

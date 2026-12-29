"""Opt-in Windows desktop palette switch. No writes until the selected host exits."""
from copy import deepcopy
import ctypes
from ctypes import wintypes as W
import json
import os
import re
import time
import tomllib

from PySide6.QtCore import QIODevice, QSaveFile, QTimer

from global_view import PALETTES
from local_io import write_json_atomic
from native_window import windows_dll


APP_ID = 'OpenAI.Codex_2p2nqsd0c76g0!App'
LAUNCH_TARGET = 'shell:AppsFolder\\' + APP_ID
BACKUP = 'codex-theme-backup.json'
MODE = 'appearanceTheme'
LEGACY_FIELDS = ('surface', 'ink', 'accent', 'accentSource', 'opaqueWindows')
FIELDS = (*LEGACY_FIELDS, 'contrast')
TABLES = ('appearanceDarkChromeTheme', 'appearanceLightChromeTheme')


def _check_fields(values):
    if not isinstance(values, dict) or MODE not in values:
        raise ValueError
    for key, value in values.items():
        if key == MODE:
            if value is not None and not isinstance(value, str):
                raise ValueError
        elif key in TABLES and isinstance(value, dict) and set(value) in (set(LEGACY_FIELDS), set(FIELDS)):
            for name, color in value.items():
                if color is None:
                    continue
                if name == 'contrast':
                    if type(color) is not int or not 0 <= color <= 100:
                        raise ValueError
                elif not isinstance(color, bool if name == 'opaqueWindows' else str):
                    raise ValueError
        else:
            raise ValueError


def _replace_table(lines, name, values, newline):
    # Require plain TOML tables and simple scalars. Preserve inline comments and other settings.
    header = re.compile(r'\s*\[' + re.escape(name) + r'\]\s*(?:#.*)?$')
    start = next((i+1 for i, line in enumerate(lines) if header.fullmatch(line.rstrip())), None)
    if start is None:
        if all(value is None for value in values.values()):
            return
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += newline
        lines.append(f'[{name}]' + newline)
        start = len(lines)
    end = next((i for i in range(start, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
    for key, value in values.items():
        pattern = re.compile(r'([ \t]*' + key + r"""[ \t]*=[ \t]*)(?:"(?:[^"\\]|\\.)*"|'[^']*'|true|false|[0-9]+)([ \t]*(?:#[^\r\n]*)?\r?\n?)""")
        for i in range(start, end):
            match = pattern.fullmatch(lines[i])
            if match:
                lines[i] = '' if value is None else match[1] + json.dumps(value) + match[2]
                break
        else:
            if value is not None:
                if not lines[start-1].endswith('\n'):
                    lines[start-1] += newline
                lines.insert(start, key + ' = ' + json.dumps(value) + newline)
                end += 1


def _render(raw, document, changes):
    _check_fields(changes)
    expected = deepcopy(document)
    text = raw.decode('utf-8-sig')
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    desktop = expected.setdefault('desktop', {})
    for key, value in changes.items():
        if key == MODE:
            table, target, values = 'desktop', desktop, {key: value}
        else:
            table, target, values = 'desktop.' + key, desktop.setdefault(key, {}), value
        if not isinstance(target, dict):
            raise ValueError
        for field, new in values.items():
            if new is None:
                target.pop(field, None)
            else:
                target[field] = new
        _replace_table(lines, table, values, newline)
    result = ''.join(lines)
    if tomllib.loads(result) != expected:
        raise ValueError('Ambiguous desktop settings')
    return result.encode('utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8')


class PaletteChange:
    """Keep the original mode and each affected palette across repeated switches."""

    def __init__(self, home, data, scene):
        self.path = home / 'config.toml'
        self.backup = data / BACKUP
        self.scene = scene  # None restores the previous appearance.
        if (self.path.is_symlink() or self.backup.is_symlink() or not self.path.is_file()
                or not os.access(self.path, os.W_OK)):
            raise ValueError
        self.original = self.backup.read_bytes() if self.backup.exists() else None
        self.saved = json.loads(self.original) if self.original is not None else {}
        if self.original is not None:
            _check_fields(self.saved)
        if scene is None and not self.saved:
            raise ValueError
        self._prepare(self.path.read_bytes())

    def _prepare(self, raw):
        document = tomllib.loads(raw.decode('utf-8-sig'))
        desktop = document.get('desktop', {})
        if not isinstance(desktop, dict):
            raise ValueError
        if self.scene is None:
            return _render(raw, document, self.saved)
        colors = PALETTES[self.scene].copy()
        mode = colors.pop('variant')
        name = TABLES[0 if mode == 'dark' else 1]
        before = desktop.get(name, {})
        if not isinstance(before, dict):
            raise ValueError
        self.saved.setdefault(MODE, desktop.get(MODE))
        # beta.6 没有备份对比度。只在第一次实际应用该主题时补记，不改另一套备份。
        saved = self.saved.setdefault(name, {})
        for key in FIELDS:
            saved.setdefault(key, before.get(key))
        _check_fields(self.saved)
        colors.update(accentSource='custom', opaqueWindows=True)
        return _render(raw, document, {MODE: mode, name: colors})

    def commit(self):
        # Codex can flush other preferences on shutdown. Patch the fresh file, never replay it.
        raw = self.path.read_bytes()
        result = self._prepare(raw)
        if self.path.is_symlink() or (self.backup.read_bytes() if self.backup.exists() else None) != self.original:
            raise ValueError
        if self.scene is not None:
            write_json_atomic(self.backup, self.saved)
        if raw != result:
            output = QSaveFile(str(self.path))
            if not output.open(QIODevice.WriteOnly):
                raise OSError
            if output.write(result) != len(result) or self.path.read_bytes() != raw:
                output.cancelWriting()
                raise OSError
            if not output.commit():
                raise OSError
        if self.scene is None:
            self.backup.unlink()


class _KeyboardInput(ctypes.Structure):
    _fields_ = [('wVk', W.WORD), ('wScan', W.WORD), ('dwFlags', W.DWORD),
                ('time', W.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class _InputData(ctypes.Union):
    # INPUT's union is sized by MOUSEINPUT, including its pointer-aligned last field.
    _fields_ = [('ki', _KeyboardInput), ('mouse', W.BYTE * (32 if ctypes.sizeof(W.HWND) == 8 else 24))]


class _Input(ctypes.Structure):
    _anonymous_ = ('data',)
    _fields_ = [('type', W.DWORD), ('data', _InputData)]


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [('cbSize', W.DWORD), ('flags', W.DWORD), ('hwndActive', W.HWND),
                ('hwndFocus', W.HWND), ('hwndCapture', W.HWND), ('hwndMenuOwner', W.HWND),
                ('hwndMoveSize', W.HWND), ('hwndCaret', W.HWND), ('rcCaret', W.RECT)]


class UnsafeFocus(OSError):
    """Do not redirect keystrokes after a focus change or conflicting input."""


class CodexProcess:
    """Pin the actual process, not its reusable PID or a window title."""
    def __init__(self, host):
        self.hwnd = W.HWND(host['hwnd'])
        self.pid = host['pid']
        self.kernel = windows_dll('kernel32')
        self.user = windows_dll('user32')
        self.user.GetForegroundWindow.restype = W.HWND
        self.user.GetAncestor.restype = W.HWND
        self.user.GetAsyncKeyState.restype = W.SHORT
        self.user.SendInput.argtypes = [W.UINT, ctypes.POINTER(_Input), ctypes.c_int]
        self.user.SendInput.restype = W.UINT
        self.kernel.OpenProcess.restype = W.HANDLE
        self.handle = W.HANDLE(self.kernel.OpenProcess(0x101000, False, self.pid))
        if not self.handle:
            raise OSError
        try:
            self._verify_identity()
            self._verify_window()
        except Exception:
            self.close()
            raise

    def _verify_identity(self):
        app = ctypes.create_unicode_buffer(256)
        size = W.DWORD(len(app))
        if self.kernel.GetApplicationUserModelId(self.handle, ctypes.byref(size), app) or app.value != APP_ID:
            raise OSError

    def _verify_window(self):
        owner = W.DWORD()
        self.user.GetWindowThreadProcessId(self.hwnd, ctypes.byref(owner))
        if owner.value != self.pid or not self.user.IsWindowVisible(self.hwnd) or self.exited():
            raise OSError

    def _check_keys(self):
        # Mouse buttons, Shift, Ctrl, Alt, Windows keys and Q must all be up.
        if any(self.user.GetAsyncKeyState(vk) & 0x8000 for vk in (1,2,4,16,17,18,91,92,81)):
            raise UnsafeFocus

    def request_exit(self, source=None):
        # Resolve the registered launch target on Qt's COM-initialized UI thread before closing.
        item = ctypes.c_void_p()
        if windows_dll('shell32').SHParseDisplayName(LAUNCH_TARGET, None, ctypes.byref(item), 0, None):
            raise OSError
        windows_dll('ole32').CoTaskMemFree(item)
        self._verify_window()
        user = self.user
        if user.IsIconic(self.hwnd) or not user.IsWindowEnabled(self.hwnd):
            raise UnsafeFocus
        self._check_keys()
        current = user.GetForegroundWindow()
        if current != self.hwnd.value:
            # Transfer focus only from the exact confirmation dialog that the user clicked.
            if not source or current != source or not user.SetForegroundWindow(self.hwnd):
                raise UnsafeFocus
            # Cross-thread activation is asynchronous. Let the target handle it before checking focus.
            if not user.SendMessageTimeoutW(self.hwnd, 0, 0, 0, 0x0002, 150, None):  # WM_NULL
                raise UnsafeFocus

        # Closing a Codex window can leave the app running in the tray. Use Quit once.
        keys = (_Input * 4)()
        for event, vk, flags in zip(keys, (17,81,81,17), (0,0,2,2)):
            event.type = 1  # INPUT_KEYBOARD
            event.ki.wVk = vk
            event.ki.dwFlags = flags
        info = _GuiThreadInfo(ctypes.sizeof(_GuiThreadInfo))
        self._verify_window()
        if (not user.GetGUIThreadInfo(0, ctypes.byref(info)) or info.flags & 0x1e
                or info.hwndActive != self.hwnd.value or not info.hwndFocus
                or user.GetAncestor(W.HWND(info.hwndFocus), 2) != self.hwnd.value):
            raise UnsafeFocus
        self._check_keys()
        if user.GetForegroundWindow() != self.hwnd.value:
            raise UnsafeFocus
        sent = user.SendInput(4, keys, ctypes.sizeof(_Input))
        if sent != 4:
            # Release only keys left down by a partial insertion. Never retry the chord.
            if sent:
                releases = (_Input * 2)(keys[2], keys[3]) if sent == 2 else (_Input * 1)(keys[3])
                user.SendInput(len(releases), releases, ctypes.sizeof(_Input))
            raise OSError

    def exited(self):
        result = self.kernel.WaitForSingleObject(self.handle, 0)
        if result not in (0, 258):
            raise OSError
        return result == 0

    def close(self):
        self.kernel.CloseHandle(self.handle)


class SceneRestart:
    def __init__(self, hud):
        self.hud = hud
        self.timer = QTimer(hud)
        self.timer.timeout.connect(self.poll)
        self.process = None

    def start(self, scene, source=None):
        if self.process:
            return '正在等待 Codex 退出。'
        host = self.hud.host
        if not host or not host.get('pid') or not host.get('hwnd') or not getattr(self.hud, 'resident', False):
            return '请先打开 Codex 主窗口，再重试。'
        if (self.hud.capture_diagnostic.get('targets') or 0) > 1:
            return '请先保存工作并关闭其他 Codex 窗口。'
        try:
            self.change = PaletteChange(self.hud.meter.home, self.hud.meter.data, scene)
        except (ValueError, OSError):
            return '无法安全读取配色或备份。请在 Codex 设置 → 外观中手动切换。'
        try:
            self.process = CodexProcess(host)
            self.process.request_exit(source)
        except UnsafeFocus:
            self.stop()
            return '未发送 Ctrl+Q。请松开按键，保持 Codex 在前台，再点一次。'
        except OSError:
            self.stop()
            return '无法请求 Codex 正常退出。请在 Codex 设置 → 外观中手动切换。'
        self.deadline = time.monotonic() + 20
        self.reminded = False
        self.timer.start(250)
        return None

    def stop(self):
        self.timer.stop()
        if self.process:
            self.process.close()
            self.process = None

    def poll(self):
        if not self.process:
            return
        try:
            exited = self.process.exited()
            if not exited and time.monotonic() < self.deadline:
                if not self.reminded and time.monotonic() >= self.deadline - 16:
                    self.reminded = True
                    self.hud._theme_message('正在等 Codex 退出。请查看退出确认框，或在 Codex 中手动退出。')
                return
        except OSError:
            exited = False
        self.stop()
        if not exited:
            self.hud._theme_message('未确认 Codex 退出，配色未改。请检查退出快捷键后重试。')
            return
        try:
            self.change.commit()
        except (OSError, ValueError):
            self.hud._theme_message('未能完成配色操作。请检查配置和备份。')
        finally:
            try:
                os.startfile(LAUNCH_TARGET)
            except OSError:
                self.hud._theme_message('无法重新打开 Codex，请从开始菜单启动。')

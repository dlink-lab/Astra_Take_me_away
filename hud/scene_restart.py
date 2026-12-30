"""Reversible desktop colors and an independent, user-triggered Codex restart."""
from copy import deepcopy
import ctypes
from ctypes import wintypes as W
import json
import os
import re
import time
import tomllib

from PySide6.QtCore import QIODevice, QSaveFile, QTimer

from global_view import PALETTES, surface_matches
from local_io import write_json_atomic
from native_window import windows_dll


APP_ID = 'OpenAI.Codex_2p2nqsd0c76g0!App'
LAUNCH_TARGET = 'shell:AppsFolder\\' + APP_ID
BACKUP = 'codex-theme-backup.json'
MODE = 'appearanceTheme'
LEGACY_FIELDS = ('surface', 'ink', 'accent', 'accentSource', 'opaqueWindows')
FIELDS = (*LEGACY_FIELDS, 'contrast')
TABLES = ('appearanceDarkChromeTheme', 'appearanceLightChromeTheme')
FIELD_NAMES = {MODE:'明暗模式', 'surface':'背景', 'ink':'文字', 'accent':'强调色',
               'accentSource':'强调色来源', 'opaqueWindows':'窗口透明效果', 'contrast':'主题对比度'}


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

    def __init__(self, home, data, scene, *, automatic=False):
        self.path = home / 'config.toml'
        self.backup = data / BACKUP
        self.scene = scene  # None restores the previous appearance.
        if (self.path.is_symlink() or self.backup.is_symlink() or not self.path.is_file()
                or not os.access(self.path, os.W_OK)):
            raise ValueError
        self.original = self.backup.read_bytes() if self.backup.exists() else None
        self.saved = json.loads(self.original) if self.original is not None else {}
        self.automatic = automatic
        self.last = {}
        if self.original is not None:
            if not isinstance(self.saved, dict):
                raise ValueError
            if '_astra' in self.saved:
                session = self.saved.pop('_astra')
                if not isinstance(session, dict) or session.get('path') != str(self.path.resolve()):
                    raise ValueError
                self.last = session.get('applied')
                _check_fields(self.last)
                self.automatic = True
            _check_fields(self.saved)
        if scene is None and not self.saved:
            raise ValueError
        if self.automatic and self.saved and not self.last:
            # 旧版备份没有写后快照。只恢复仍等于旧预设的字段。
            desktop = tomllib.loads(self.path.read_text('utf-8-sig')).get('desktop', {})
            if not isinstance(desktop, dict):
                raise ValueError
            for table, name in zip(TABLES, ('cosmos','ocean')):
                if table not in self.saved:
                    continue
                colors = PALETTES[name].copy()
                mode = colors.pop('variant')
                colors.update(accentSource='custom', opaqueWindows=True)
                if name == 'ocean':
                    colors.update(surface='#D5F7FC', ink='#0D2A3F', accent='#065C8C')
                self.last[table] = colors
                if desktop.get(MODE) == mode:
                    self.last[MODE] = mode
            self.last.setdefault(MODE, self.saved[MODE])
        self._prepare(self.path.read_bytes())

    def _retain_edits(self, desktop):
        # 只接管上次由 Astra 写入的字段。用户后来修改的值成为新的恢复值。
        if not self.last:
            return
        if desktop.get(MODE) != self.last[MODE]:
            self.saved[MODE] = desktop.get(MODE)
        for name in TABLES:
            current = desktop.get(name, {})
            if not isinstance(current, dict):
                raise ValueError
            for field, value in self.last.get(name, {}).items():
                if current.get(field) != value and field in self.saved.get(name, {}):
                    self.saved[name][field] = current.get(field)
        _check_fields(self.saved)

    def differences(self):
        """Read back only affected fields. Never include config values or parser errors in notices."""
        if self.path.is_symlink():
            raise ValueError
        desktop = tomllib.loads(self.path.read_text('utf-8-sig')).get('desktop')
        if not isinstance(desktop, dict):
            raise ValueError
        changed = []
        for key, value in self.expected.items():
            group, fields = (desktop,{key:value}) if key == MODE else (desktop.get(key,{}),value)
            if not isinstance(group, dict):
                raise ValueError
            for field, expected in fields.items():
                actual = group.get(field)
                if field in ('surface','ink','accent') and isinstance(actual,str) and isinstance(expected,str):
                    actual, expected = actual.lower(), expected.lower()
                if type(actual) is not type(expected) or actual != expected:
                    changed.append(FIELD_NAMES[field])
        return list(dict.fromkeys(changed))

    def _prepare(self, raw):
        document = tomllib.loads(raw.decode('utf-8-sig'))
        desktop = document.get('desktop', {})
        if not isinstance(desktop, dict):
            raise ValueError
        self._retain_edits(desktop)
        if self.scene is None:
            self.expected = self.saved
            return _render(raw, document, self.expected)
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
        self.expected = {MODE: mode, name: colors}
        return _render(raw, document, self.expected)

    def commit(self):
        # Codex can flush other preferences on shutdown. Patch the fresh file, never replay it.
        raw = self.path.read_bytes()
        result = self._prepare(raw)
        if self.path.is_symlink() or (self.backup.read_bytes() if self.backup.exists() else None) != self.original:
            raise ValueError
        if self.scene is not None:
            backup = self.saved.copy()
            if self.automatic:
                backup['_astra'] = dict(path=str(self.path.resolve()), applied={**self.last, **self.expected})
            write_json_atomic(self.backup, backup)
        self._write(raw, result)
        if self.scene is None and not self.differences():
            self.backup.unlink()
        return raw != result

    def reassert(self):
        # 客户端退出时可能将旧颜色写回。只重放刚确认的颜色，不改最初备份。
        raw = self.path.read_bytes()
        document = tomllib.loads(raw.decode('utf-8-sig'))
        self._write(raw, _render(raw, document, self.expected))

    def _write(self, raw, result):
        if self.path.is_symlink():
            raise ValueError
        if raw != result:
            output = QSaveFile(str(self.path))
            if not output.open(QIODevice.WriteOnly):
                raise OSError
            if output.write(result) != len(result) or self.path.read_bytes() != raw:
                output.cancelWriting()
                raise OSError
            if not output.commit():
                raise OSError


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
        self.checking = False
        self.problem = ''
        self.new_host = None
        self.deferred = False
        self.managed = False
        self.applied = None

    def apply(self, scene):
        """立即写入或恢复，退出 Codex 始终需要单独点击。"""
        if not self.profile_matches():
            raise ValueError
        change = PaletteChange(self.hud.meter.home, self.hud.meter.data, scene, automatic=True)
        changed = change.commit()
        self.applied = change
        self.managed = scene is not None
        if change.differences():
            raise ValueError
        return changed

    def restore(self):
        if not self.managed:
            return False
        return self.apply(None)

    def profile_matches(self):
        # The standalone launcher resolves CODEX_HOME or the migrated profile. Never guess
        # a different config from a window title or search other users' directories.
        profile = getattr(self.hud, 'desktop_profile', None)
        if profile is None:
            return True
        try:
            return profile() == (self.hud.meter.home, self.hud.meter.data)
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def start(self, scene, source=None, *, already_applied=False):
        if self.process:
            return '正在等待 Codex 退出。'
        if self.checking:
            return '正在验证重启后的配色。'
        host = self.hud.host
        if not host or not host.get('pid') or not host.get('hwnd') or not getattr(self.hud, 'resident', False):
            return '请先打开 Codex 主窗口，再重试。'
        if (self.hud.capture_diagnostic.get('targets') or 0) > 1:
            return '请先保存工作并关闭其他 Codex 窗口。'
        if not self.profile_matches():
            return '配置目录与 Astra 启动时不一致。请重新打开 Astra 后再试。'
        try:
            if already_applied:
                self.change = self.applied
                if not self.change or self.change.scene != scene or self.change.differences():
                    raise ValueError
            else:
                self.change = PaletteChange(self.hud.meter.home, self.hud.meter.data, scene,
                                            automatic=scene is not None)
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
        self.problem = ''
        self.deferred = False
        self.old_pid = host['pid']
        self.deadline = time.monotonic() + 20
        self.reminded = False
        self.timer.start(250)
        return None

    def stop(self):
        self.timer.stop()
        self.checking = False
        self.new_host = None
        self.deferred = False
        if self.process:
            self.process.close()
            self.process = None

    def poll(self):
        if self.checking:
            self._wait_for_window()
            return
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
            self._fail('未确认 Codex 退出。请检查退出快捷键后重试。')
            return
        error = ''
        try:
            if self.profile_matches():
                if self.change is self.applied:
                    self.change.reassert()
                else:
                    self.change.commit()
                    self.applied = self.change
                self.managed = self.change.scene is not None
                error = self._config_error(reopened=False)
            else:
                error = '配置目录与 Astra 启动时不一致。请重新打开 Astra 后再试。'
        except (OSError, ValueError):
            error = '配色写入或备份失败。请检查配置文件的写入权限和备份。'
        try:
            os.startfile(LAUNCH_TARGET)
        except OSError:
            self._fail((error + '\n' if error else '') + '无法重新打开 Codex，请从开始菜单启动。')
            return
        if error:
            self._fail(error)
        elif self.change.scene is not None:
            self.checking = True
            self.hud._reset_scene_check()
            self.deadline = time.monotonic() + 45
            self.timer.start(500)

    def _config_error(self, *, reopened):
        if not self.profile_matches():
            return '配置目录与 Astra 启动时不一致。请重新打开 Astra 后再试。'
        try:
            changed = self.change.differences()
        except (OSError, ValueError):
            return '无法回读 config.toml。请检查文件是否存在且格式正确。'
        if not changed:
            return ''
        reason = '重启后以下配置与写入时不同' if reopened else '保存后回读不一致'
        return reason + ' · ' + ' / '.join(changed)

    def _fail(self, reason):
        self.stop()
        if self.change.scene is not None and self.change.scene == self.hud.global_theme:
            self.problem = reason
            if self.hud.host and self.hud.visible and self.hud.app_active:
                self.hud._show_scene_palette()
                return
            self.deferred = True
        self.hud._theme_message(reason)

    def _wait_for_window(self):
        now = time.monotonic()
        host = self.hud.host or {}
        key = (host.get('pid'),host.get('hwnd'))
        if now >= self.deadline:
            if not self.new_host:
                self._fail('未连接到重启后的 Codex 新窗口。请打开主窗口后重试。')
            else:
                self._fail(self._config_error(reopened=True) or
                           '没有取得稳定的背景样本。请让对话区保持可见，避免遮挡或滚动。')
            return
        if not all(key) or key[0] == self.old_pid or key == self.new_host:
            return
        try:
            # Same package and live HWND checks as before restart, without a quit request.
            process = CodexProcess(host)
        except OSError:
            return
        process.close()
        self.new_host = key
        self.connected_at = now
        self.matches = self.misses = 0
        self.previous_mismatch = ()
        self.hud._surface_task = None
        self.hud._theme_check_at = 0
        self.hud._scene_style = self.hud._scene_color = None

    def observe(self, samples):
        """Consume the HUD's existing background samples only during the restart check."""
        host = self.hud.host or {}
        if not self.checking or self.new_host != (host.get('pid'),host.get('hwnd')):
            return
        age = time.monotonic() - self.connected_at
        if age < 3:
            return
        scene = self.change.scene
        wrong = tuple(name for name,color in samples.items() if color and not surface_matches(scene,color))
        complete = all(samples.get(name) for name in ('正文','左侧','顶部'))
        self.matches = self.matches+1 if complete and not wrong else 0
        self.misses = self.misses+1 if wrong and wrong == self.previous_mismatch else int(bool(wrong))
        self.previous_mismatch = wrong
        if self.matches < 2 and (self.misses < 3 or age < 9):
            return
        error = self._config_error(reopened=True)
        if error:
            self._fail(error)
        elif wrong:
            detail = '  /  '.join(name+' '+samples[name].upper() for name in wrong)
            reason = ('配置已保存，但正文底色仍有差异。请核对 Codex 外观和配置目录。' if '正文' in wrong else
                      '正文已匹配，边缘仍有色差。请检查 Codex 的侧栏透明设置。')
            self._fail(reason + '\n' + detail + '\n目标底色 ' + PALETTES[scene]['surface'])
        else:
            self.stop()
            self.hud._theme_check_at = float('inf')
            self.hud._theme_message('Codex 已重启，配色验证通过。')

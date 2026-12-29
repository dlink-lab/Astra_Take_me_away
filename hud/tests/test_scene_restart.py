"""The real Codex process and user settings are never touched in these tests."""
from concurrent.futures import Future
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from hud_qt import QtHUDWindow
from scene_restart import APP_ID, BACKUP, PaletteChange


SOURCE = (b'\xef\xbb\xbf[desktop]\r\nappearanceTheme = "system" # original\r\n'
          b'[desktop.appearanceDarkChromeTheme]\r\nsurface = "#123456"  # custom\r\n'
          b'opaqueWindows = false\r\ncontrast = 53\r\n[desktop.appearanceLightChromeTheme]\r\n'
          b'ink = "#008899"\r\n[other]\r\nexample = "private"\r\n')


class PaletteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root/'config.toml'
        self.config.write_bytes(SOURCE)
        self.backup = self.root/BACKUP

    def change(self, theme):
        return PaletteChange(self.root, self.root, theme)

    def test_round_trip_both_palettes_preserves_original_and_unrelated_edits(self):
        for scene, mode, surface in [('cosmos','dark','#000003'),('ocean','light','#D5F7FC'),('cosmos','dark','#000003')]:
            self.change(scene).commit()
            raw = self.config.read_bytes()
            desktop = tomllib.loads(raw.decode('utf-8-sig'))['desktop']
            self.assertEqual(desktop['appearanceTheme'],mode)
            self.assertEqual(desktop['appearance'+mode.title()+'ChromeTheme']['surface'],surface)
            self.assertNotIn(b'private',self.backup.read_bytes())
            self.assertNotIn(b'contrast',self.backup.read_bytes())
        restore = self.change(None)
        self.config.write_bytes(raw.replace(b'53',b'61'))
        restore.commit()
        self.assertEqual(self.config.read_bytes(),SOURCE.replace(b'53',b'61'))
        self.assertFalse(self.backup.exists())

    def test_new_sections_and_missing_mode_are_reversible(self):
        self.config.write_bytes(b'example = 1')
        self.change('cosmos').commit()
        self.change(None).commit()
        restored = tomllib.loads(self.config.read_text('utf-8'))
        self.assertEqual(restored['example'],1)
        self.assertNotIn('appearanceTheme',restored['desktop'])
        self.assertFalse(restored['desktop']['appearanceDarkChromeTheme'])

    def test_corrupt_or_unexpected_backup_never_applied(self):
        for raw in (b'',b'[]',b'{"appearanceTheme":"light","unrelated":"bad"}'):
            self.backup.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.change(None)
            self.assertEqual(self.config.read_bytes(),SOURCE)

    def test_backup_failure_and_changed_backup_preserve_config(self):
        change = self.change('cosmos')
        with patch('scene_restart.write_json_atomic',side_effect=OSError), self.assertRaises(OSError):
            change.commit()
        self.backup.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            change.commit()
        self.assertEqual(self.config.read_bytes(),SOURCE)

    def test_invalid_or_ambiguous_config_is_rejected(self):
        for raw in (b'[bad',b'desktop = {appearanceTheme="light"}',b'[desktop]\nappearanceTheme=3'):
            self.config.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.change('cosmos')
            self.assertEqual(self.config.read_bytes(),raw)
            self.assertFalse(self.backup.exists())


@unittest.skipUnless(os.name=='nt','Windows global themes')
class RestartTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        w = self.w = QtHUDWindow(home=root/'home',data=root/'data',start_services=False)
        w.meter.home.mkdir(exist_ok=True)
        self.config = w.meter.home/'config.toml'
        self.config.write_bytes(SOURCE)
        self.backup = w.meter.data/BACKUP
        w.resident = True
        w.host = dict(hwnd=1,pid=1)
        self.proc = self.enterContext(patch('scene_restart.CodexProcess')).return_value
        self.launch = self.enterContext(patch('scene_restart.os.startfile'))
        self.hint = self.enterContext(patch.object(w,'_theme_message'))
        self.job = w.scene_restart

    def tearDown(self):
        self.w.close()
        self.w.meter.db.close()
        self.w.deleteLater()
        self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def sample(self, color):
        self.w._scene_host = 1
        self.w._surface_task = Future()
        self.w._surface_task.set_result(color)
        self.w._theme_check_at = float('inf')
        self.w._check_scene_background(self.w.host)

    def click(self, label):
        dialog = self.w.palette_dialog
        self.assertTrue(dialog.isVisible())
        button = next(b for b in dialog.findChildren(QPushButton) if b.text()==self.w.ui(label))
        QTest.mouseClick(button, Qt.LeftButton)

    def test_manual_mismatch_prompts_once_later_and_startup_do_nothing(self):
        self.sample('#000003')
        self.assertIsNone(self.w.palette_dialog)
        self.w.set_global_view('cosmos', interactive=True)
        self.sample('#d5f7fc')
        self.click('稍后')
        self.sample('#d5f7fc')
        self.assertFalse(self.w.palette_dialog.isVisible())
        self.w.set_global_view('ocean',interactive=True)
        self.sample('#d5f7fc')
        self.assertIsNone(self.w.palette_dialog)
        self.proc.request_exit.assert_not_called()
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.config.read_bytes(),SOURCE)

    def test_apply_only_after_exit_then_restore_even_when_off(self):
        self.w.set_global_view('cosmos',interactive=True)
        self.sample('#181818')
        self.click('应用配色并重启 Codex')
        self.assertIsNotNone(self.job.start('ocean'))
        self.proc.request_exit.assert_called_once()
        self.proc.exited.return_value = False
        self.job.poll()
        self.launch.assert_not_called()
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.proc.exited.return_value = True
        self.job.poll()
        self.job.poll()
        self.launch.assert_called_once_with('shell:AppsFolder\\'+APP_ID)
        self.assertIn(b'#000003',self.config.read_bytes())
        self.w.set_global_view('off')
        menu = self.w._build_context_menu()
        themes = next(a.menu() for a in menu.actions() if a.text()==self.w.ui('外观主题'))
        scenes = next(a.menu() for a in themes.actions() if a.text()==self.w.ui('Codex 全局主题'))
        next(a for a in scenes.actions() if a.text()==self.w.ui('恢复原配色…')).trigger()
        self.click('恢复原配色并重启 Codex')
        self.job.poll()
        self.assertEqual(self.launch.call_count,2)
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.w.global_theme,'off')

    def test_timeout_never_writes_or_launches(self):
        self.assertIsNone(self.job.start('ocean'))
        self.proc.exited.return_value = False
        self.job.deadline = 0
        self.job.poll()
        self.proc.close.assert_called_once()
        self.assertFalse(self.job.timer.isActive())
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.assertFalse(self.backup.exists())
        self.launch.assert_not_called()

    def test_launch_failure_is_reported_and_backup_kept(self):
        self.assertIsNone(self.job.start('ocean'))
        self.proc.exited.return_value = True
        self.launch.side_effect = OSError
        self.job.poll()
        self.assertTrue(self.backup.exists())
        self.hint.assert_called_once_with('无法重新打开 Codex，请从开始菜单启动。')

    def test_muted_mismatch_does_not_open_dialog(self):
        self.w.display_options['hidden_scene_tips'] = ['cosmos']
        self.w.set_global_view('cosmos', interactive=True)
        self.sample('#d5f7fc')
        self.assertIsNone(self.w.palette_dialog)
        self.hint.assert_not_called()
        self.w._show_scene_palette()
        self.click('稍后')
        self.proc.request_exit.assert_not_called()

    def test_reject_extra_windows_invalid_config_or_failed_close(self):
        self.w.capture_diagnostic['targets'] = 2
        self.assertTrue(self.job.start('ocean'))
        self.w.capture_diagnostic['targets'] = 1
        self.config.write_bytes(b'invalid')
        self.assertTrue(self.job.start('ocean'))
        self.proc.request_exit.assert_not_called()
        self.config.write_bytes(SOURCE)
        self.proc.request_exit.side_effect = OSError
        self.assertTrue(self.job.start('ocean'))
        self.proc.close.assert_called_once()
        self.launch.assert_not_called()
        self.assertFalse(self.backup.exists())

    def test_restart_even_if_write_fails_after_exit(self):
        self.assertIsNone(self.job.start('cosmos'))
        self.proc.exited.return_value = True
        with patch('scene_restart.write_json_atomic',side_effect=OSError):
            self.job.poll()
        self.launch.assert_called_once()
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.hint.assert_called_once()

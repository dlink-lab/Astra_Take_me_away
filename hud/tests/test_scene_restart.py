"""The real Codex process and user settings are never touched in these tests."""
from concurrent.futures import Future
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from hud_qt import QtHUDWindow
from scene_restart import APP_ID, BACKUP, CodexProcess, PaletteChange, UnsafeFocus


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
        for scene, mode, surface in [('cosmos','dark','#000003'),('ocean','light','#C5F2FA'),('cosmos','dark','#000003')]:
            self.change(scene).commit()
            raw = self.config.read_bytes()
            desktop = tomllib.loads(raw.decode('utf-8-sig'))['desktop']
            self.assertEqual(desktop['appearanceTheme'],mode)
            palette = desktop['appearance'+mode.title()+'ChromeTheme']
            self.assertEqual(palette['surface'],surface)
            self.assertEqual(palette['contrast'],60 if mode=='dark' else 45)
            self.assertIs(palette['opaqueWindows'],True)
            self.assertNotIn(b'private',self.backup.read_bytes())
            self.assertEqual(json.loads(self.backup.read_bytes())['appearanceDarkChromeTheme']['contrast'],53)
        restore = self.change(None)
        self.config.write_bytes(raw.replace(b'private',b'edited'))
        restore.commit()
        self.assertEqual(self.config.read_bytes(),SOURCE.replace(b'private',b'edited'))
        self.assertFalse(self.backup.exists())

    def test_legacy_backup_does_not_reset_contrast_until_that_palette_is_applied(self):
        old = dict(surface='#123456',ink=None,accent=None,accentSource=None,opaqueWindows=False)
        saved = dict(appearanceTheme='system',appearanceDarkChromeTheme=old,
                     appearanceLightChromeTheme=dict(old,surface=None,ink='#008899',opaqueWindows=None))
        original = SOURCE.replace(b'contrast = 53',b'contrast = 53 # dark').replace(
            b'ink =',b'contrast = 71 # light\r\nink =').replace(
            b'[desktop]',b'[desktop]\r\naccessibilityHighContrast = true')
        for apply in (False,True):
            self.config.write_bytes(original.replace(b'#123456',b'#000003'))
            self.backup.write_text(json.dumps(saved),'utf8')
            if apply:
                self.change('ocean').commit()
                after = json.loads(self.backup.read_bytes())
                self.assertEqual(after['appearanceDarkChromeTheme'],old)
                self.assertEqual(after['appearanceLightChromeTheme']['contrast'],71)
                self.assertIn(b'contrast = 45 # light',self.config.read_bytes())
                self.assertIn(b'accessibilityHighContrast = true',self.config.read_bytes())
            self.change(None).commit()
            self.assertEqual(self.config.read_bytes(),original)

    def test_bad_contrast_rejected_before_exit(self):
        for value in (b'true',b'"60"',b'-1',b'101'):
            self.config.write_bytes(SOURCE.replace(b'53',value))
            with self.assertRaises(ValueError):
                self.change('cosmos')
            self.assertFalse(self.backup.exists())

    def test_ocean_replaces_legacy_blue_accent_and_restores_original(self):
        self.change('ocean').commit()
        old = self.config.read_bytes().replace(b'#C5F2FA',b'#D5F7FC').replace(
            b'#0B3E64',b'#0D2A3F').replace(b'#006747',b'#065C8C')
        self.config.write_bytes(old)
        PaletteChange(self.root,self.root,'ocean',automatic=True).commit()
        for color in (b'#C5F2FA',b'#0B3E64',b'#006747'):
            self.assertIn(color,self.config.read_bytes())
        self.change(None).commit()
        self.assertEqual(self.config.read_bytes(),SOURCE)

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


@unittest.skipUnless(os.name=='nt','Windows quit request')
class QuitCommandTests(unittest.TestCase):
    def setUp(self):
        # Never send input or window messages to the live desktop.
        self.process = CodexProcess.__new__(CodexProcess)
        self.process.hwnd = ctypes.c_void_p(123)
        self.process.pid = 456
        self.process.handle = 789
        self.process.kernel = Mock()
        self.process.kernel.WaitForSingleObject.return_value = 258
        user = self.user = self.process.user = Mock()
        def owner(hwnd, pid):
            pid._obj.value = 456
            return 42
        def focus(thread, info):
            info._obj.hwndActive = 123
            info._obj.hwndFocus = 124
            return True
        user.GetWindowThreadProcessId.side_effect = owner
        user.GetGUIThreadInfo.side_effect = focus
        user.GetAncestor.return_value = 123
        user.GetForegroundWindow.return_value = 123
        user.IsIconic.return_value = False
        user.GetAsyncKeyState.return_value = 0
        user.SendInput.return_value = 4
        api = self.enterContext(patch('scene_restart.windows_dll')).return_value
        api.SHParseDisplayName.return_value = 0

    def test_quit_is_one_ctrl_q_chord_never_window_close(self):
        self.process.request_exit()
        self.user.PostMessageW.assert_not_called()
        self.user.SendInput.assert_called_once()
        count, events, size = self.user.SendInput.call_args.args
        self.assertEqual((count,size),(4,40 if ctypes.sizeof(ctypes.c_void_p)==8 else 28))
        self.assertEqual([(e.type,e.ki.wVk,e.ki.dwFlags) for e in events],
                         [(1,17,0),(1,81,0),(1,81,2),(1,17,2)])

    def test_only_the_clicked_dialog_can_return_focus_to_codex(self):
        self.user.GetForegroundWindow.side_effect = [999, 123]
        self.process.request_exit(999)
        self.user.SetForegroundWindow.assert_called_once_with(self.process.hwnd)
        self.user.SendMessageTimeoutW.assert_called_once_with(self.process.hwnd,0,0,0,2,150,None)
        self.user.SendInput.assert_called_once()

    def test_slow_activation_or_missing_keyboard_focus_cancels_quit(self):
        self.user.GetForegroundWindow.return_value = 999
        self.user.SendMessageTimeoutW.return_value = 0
        with self.assertRaises(UnsafeFocus):
            self.process.request_exit(999)
        self.user.GetForegroundWindow.return_value = 123
        self.user.GetGUIThreadInfo.side_effect = None
        self.user.GetGUIThreadInfo.return_value = False
        with self.assertRaises(UnsafeFocus):
            self.process.request_exit()
        self.user.SendInput.assert_not_called()

    def test_focus_stolen_before_or_after_activation_cancels_quit(self):
        for sequence in ([555], [999,555], [123,555]):
            self.user.GetForegroundWindow.side_effect = sequence
            with self.assertRaises(UnsafeFocus):
                self.process.request_exit(999)
            self.user.SendInput.assert_not_called()
        self.user.SetForegroundWindow.assert_called_once()

    def test_foreign_child_or_disabled_host_never_receives_keys(self):
        self.user.GetAncestor.return_value = 333
        with self.assertRaises(UnsafeFocus):
            self.process.request_exit()
        self.user.GetAncestor.return_value = 123
        self.user.IsWindowEnabled.return_value = False
        with self.assertRaises(UnsafeFocus):
            self.process.request_exit()
        self.user.SendInput.assert_not_called()

    def test_pressed_keys_or_refused_activation_abort_without_input(self):
        self.user.GetForegroundWindow.return_value = 999
        for held in (16,17,18,81,91,92,1,2):
            self.user.GetAsyncKeyState.side_effect = lambda key: 0x8000 if held == key else 0
            with self.assertRaises(UnsafeFocus):
                self.process.request_exit(999)
        self.user.SetForegroundWindow.assert_not_called()
        self.user.GetAsyncKeyState.side_effect = None
        self.user.SetForegroundWindow.return_value = False
        with self.assertRaises(UnsafeFocus):
            self.process.request_exit(999)
        self.user.SendInput.assert_not_called()

    def test_partial_input_only_releases_keys_never_retries_quit(self):
        self.user.SendInput.side_effect = [2,2]
        with self.assertRaises(OSError):
            self.process.request_exit()
        self.assertEqual(self.user.SendInput.call_count,2)
        releases = self.user.SendInput.call_args.args[1]
        self.assertEqual([(e.ki.wVk,e.ki.dwFlags) for e in releases],[(81,2),(17,2)])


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

    def sample(self, color, **edges):
        self.w._scene_host = self.w.host['hwnd']
        self.w._surface_task = Future()
        sample = {'正文':color,'左侧':color,'顶部':color,**edges} if self.job.checking else color
        self.w._surface_task.set_result(sample)
        self.w._theme_check_at = float('inf')
        self.w._check_scene_background(self.w.host)

    def click(self, label):
        dialog = self.w.palette_dialog
        self.assertTrue(dialog.isVisible())
        button = next(b for b in dialog.findChildren(QPushButton) if b.text()==self.w.ui(label))
        QTest.mouseClick(button, Qt.LeftButton)

    def test_selection_applies_now_later_does_not_restart_off_restores(self):
        self.sample('#000003')
        self.assertIsNone(self.w.palette_dialog)
        self.w.set_global_view('cosmos', interactive=True)
        self.assertIn(b'#000003', self.config.read_bytes())
        self.assertTrue(self.backup.exists())
        self.assertEqual({b.text() for b in self.w.palette_dialog.findChildren(QPushButton)},
                         {self.w.ui('稍后'),self.w.ui('重启 Codex')})
        self.sample('#d5f7fc')
        self.click('稍后')
        self.sample('#d5f7fc')
        self.assertFalse(self.w.palette_dialog.isVisible())
        self.w.set_global_view('ocean',interactive=True)
        self.assertIn(b'#C5F2FA',self.config.read_bytes())
        self.click('稍后')
        self.w.set_global_view('off',interactive=True)
        self.click('稍后')
        self.proc.request_exit.assert_not_called()
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.config.read_bytes(),SOURCE)

    def test_close_preserves_manual_edits_and_original_mode_for_both_palettes(self):
        for scene in ('cosmos','ocean','cosmos'):
            self.w.set_global_view(scene,interactive=True)
            self.click('稍后')
        self.config.write_bytes(self.config.read_bytes().replace(
            b'contrast = 45',b'contrast = 56').replace(b'private',b'edited'))
        self.w.close(manual=True)
        self.assertFalse(self.backup.exists())
        doc = tomllib.loads(self.config.read_text('utf-8-sig'))
        self.assertEqual(doc['desktop']['appearanceTheme'],'system')
        self.assertEqual(doc['desktop']['appearanceLightChromeTheme']['contrast'],56)
        self.assertEqual(doc['desktop']['appearanceDarkChromeTheme']['surface'],'#123456')
        self.assertEqual(doc['other']['example'],'edited')
        self.launch.assert_not_called()

    def test_resume_and_abandoned_session_recovery(self):
        self.w.resume_scene_palette()
        self.assertFalse(self.backup.exists())
        self.w.set_global_view('ocean',interactive=True)
        self.click('稍后')
        self.w.release_scene_palette()
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.w.resume_scene_palette()
        self.assertIn(b'#C5F2FA',self.config.read_bytes())
        self.job.managed=False
        self.w.display_options.pop('manage_scene_palette')
        self.w.resume_scene_palette()
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.assertFalse(self.backup.exists())

    def test_existing_manual_palette_is_restored_on_exit_without_upgrade_write(self):
        PaletteChange(self.w.meter.home,self.w.meter.data,'cosmos').commit()
        before = self.config.read_bytes()
        self.w.resume_scene_palette()
        self.assertEqual(before,self.config.read_bytes())
        self.w.close()
        self.assertEqual(SOURCE,self.config.read_bytes())
        self.assertFalse(self.backup.exists())

    def test_restore_after_shutdown_flush_does_not_touch_other_fields(self):
        self.w.set_global_view('cosmos', interactive=True)
        self.click('重启 Codex')
        self.config.write_bytes(SOURCE.replace(b'private',b'edited'))
        self.proc.exited.return_value = True
        self.job.poll()
        applied = self.config.read_bytes()
        self.assertIn(b'#000003',applied)
        self.w.set_global_view('off',interactive=True)
        self.click('重启 Codex')
        self.config.write_bytes(applied)
        self.job.poll()
        self.assertEqual(SOURCE.replace(b'private',b'edited'),self.config.read_bytes())
        self.assertFalse(self.backup.exists())

    def test_test_build_and_busy_desktop_never_write_or_draw_a_second_layer(self):
        with patch('hud_qt.release.TEST',True):
            self.assertIsNone(self.w._create_global_view())
            self.w.set_global_view('cosmos',interactive=True)
            self.assertFalse(self.w._claim_scene())
            with patch.object(self.w,'show_overlay') as show:
                self.w._ui_show()
                show.assert_not_called()
        self.w._scene_services = True
        with patch('hud_qt.create_mutex',return_value=None):
            self.w.set_global_view('cosmos',interactive=True)
            self.assertEqual(self.w.global_theme,'ocean')
            self.assertFalse(self.backup.exists())
            self.assertEqual(self.config.read_bytes(),SOURCE)
        self.launch.assert_not_called()

    def test_saved_sky_on_light_and_ocean_on_dark_keep_one_scene_while_waiting(self):
        from global_ocean import OceanFrame
        from global_cosmos import SkyFrame
        bounds = dict(x=-3800,y=0,width=960,height=610)
        self.w.host.update(bounds)
        for scene,previous,target,layer in (('cosmos','#D5F7FC','#000003',OceanFrame),
                                             ('ocean','#000003','#C5F2FA',SkyFrame)):
            self.w.visible = self.w.app_active = False
            self.w.set_global_view(scene)
            self.w.resume_scene_palette()
            self.assertIn(target.encode(), self.config.read_bytes())
            self.assertTrue(self.job.managed)
            self.w.visible = self.w.app_active = True
            self.sample(previous)
            self.click('稍后')
            with patch('hud_qt.client_frame',return_value=bounds), \
                    patch.object(layer,'sync',autospec=True) as old, \
                    patch.object(self.w.global_view,'sync') as new:
                self.w._sync_global_view()
                self.assertIsInstance(self.w._waiting_view,layer)
                old.assert_called_once()
                new.assert_not_called()
                self.assertEqual(self.w.global_theme,scene)
                self.sample(target)
                self.w._sync_global_view()
                self.assertIsNone(self.w._waiting_view)
                new.assert_called_once()
            self.w.release_scene_palette()
            self.assertEqual(self.config.read_bytes(),SOURCE)

    def test_profile_change_and_invalid_config_fail_without_switching(self):
        self.w.desktop_profile=lambda: (self.w.meter.home.parent,self.w.meter.data)
        self.w.set_global_view('cosmos',interactive=True)
        self.assertEqual(self.w.global_theme,'ocean')
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.w.desktop_profile=None
        self.config.write_bytes(b'[bad')
        self.w.set_global_view('cosmos',interactive=True)
        self.assertEqual(self.w.global_theme,'ocean')
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.config.read_bytes(),b'[bad')

    def test_visible_scenes_distinguish_wrong_tint_from_matching_surface(self):
        for scene,wrong,correct,painted,opposite in (
                ('cosmos','#0C0C0C','#000003','#010105','#FFFFFF'),
                ('ocean','#FFFFFF','#C5F2FA','#BAEDF6','#000003')):
            self.w.set_global_view(scene,interactive=True)
            self.sample(wrong)
            self.assertTrue(self.w._scene_ready())
            self.assertFalse(self.w._scene_matched())
            self.assertTrue(self.w.palette_dialog.simple)
            self.click('稍后')
            self.w._show_scene_palette()
            dialog = self.w.palette_dialog
            self.assertTrue(dialog.isVisible())
            self.assertIn(self.w.ui('已显示，配色有差异'),dialog.background.text())
            for color in (correct,painted):
                self.sample(color)
                self.assertTrue(self.w._scene_matched())
                self.assertIn(self.w.ui('已匹配'),dialog.background.text())
            self.sample(opposite)
            self.assertFalse(self.w._scene_ready())
            self.assertIn(self.w.ui('等待深色背景' if scene=='cosmos' else '等待浅色背景'),dialog.background.text())
            self.click('稍后')
        self.proc.request_exit.assert_not_called()
        self.assertTrue(self.backup.exists())

    def test_apply_before_restart_and_restart_after_restore_without_reapplying(self):
        self.w.set_global_view('cosmos',interactive=True)
        self.sample('#181818')
        self.click('重启 Codex')
        self.assertIsNotNone(self.job.start('ocean'))
        self.proc.request_exit.assert_called_once()
        self.proc.exited.return_value = False
        self.job.poll()
        self.launch.assert_not_called()
        self.assertIn(b'#000003',self.config.read_bytes())
        self.proc.exited.return_value = True
        self.job.poll()
        self.job.poll()
        self.launch.assert_called_once_with('shell:AppsFolder\\'+APP_ID)
        self.assertIn(b'#000003',self.config.read_bytes())
        self.w.set_global_view('off', interactive=True)
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.click('重启 Codex')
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

    def restart_for_verification(self, scene):
        self.w.set_global_view(scene)
        self.assertIsNone(self.job.start(scene))
        self.proc.exited.return_value = True
        self.job.poll()
        self.assertTrue(self.job.checking)
        self.w.host = dict(pid=2,hwnd=2)
        self.w.visible = self.w.app_active = True
        self.job.poll()
        self.job.connected_at -= 12

    def test_restart_requires_fresh_process_and_stable_samples(self):
        for scene,color in [('cosmos','#010105'),('ocean','#c7f2f9')]:
            self.w.host = dict(pid=1,hwnd=1)
            self.restart_for_verification(scene)
            self.sample('#181819')
            self.sample(color)
            self.assertTrue(self.job.checking)
            self.sample(color)
            self.assertFalse(self.job.checking)
            self.assertFalse(self.job.problem)
            self.assertFalse(self.job.timer.isActive())
            self.assertIn('验证通过',self.hint.call_args.args[0])
        self.assertEqual(self.launch.call_count,2)

    def test_report_actual_gray_or_white_then_retry_only_on_explicit_click(self):
        for scene,color,target in [('cosmos','#181819','#000003'),('ocean','#ECF9FC','#C5F2FA')]:
            self.w.host = dict(pid=1,hwnd=1)
            self.restart_for_verification(scene)
            self.proc.request_exit.reset_mock()
            for _ in range(3):
                self.sample(color)
            self.assertFalse(self.job.checking)
            self.assertIn(color,self.job.problem)
            self.assertIn(target,self.job.problem)
            self.assertTrue(self.w.palette_dialog.isVisible())
            self.proc.request_exit.assert_not_called()
            self.click('稍后')
            self.w._show_scene_palette()
            self.click('重新应用并重启 Codex')
            self.proc.request_exit.assert_called_once()
            self.job.stop()

    def test_rewritten_settings_win_over_matching_pixels(self):
        self.restart_for_verification('cosmos')
        self.config.write_bytes(self.config.read_bytes().replace(b'contrast = 60',b'contrast = 31')
                                .replace(b'opaqueWindows = true',b'opaqueWindows = false'))
        self.sample('#000003')
        self.sample('#000003')
        self.assertIn('对比度',self.job.problem)
        self.assertIn('窗口透明',self.job.problem)
        self.assertNotIn('private',self.job.problem)
        self.assertTrue(self.backup.exists())

    def test_matching_chat_does_not_hide_gray_edges(self):
        self.restart_for_verification('cosmos')
        for _ in range(3):
            self.sample('#000105',左侧='#1C1C1E',顶部='#1B1C1F')
        self.assertIn('正文已匹配',self.job.problem)
        self.assertIn('左侧 #1C1C1E',self.job.problem)
        self.assertIn('顶部 #1B1C1F',self.job.problem)
        self.assertEqual(self.launch.call_count,1)

    def test_occluded_area_cannot_pass_and_failure_is_deferred_when_hidden(self):
        self.restart_for_verification('ocean')
        for _ in range(3):
            self.sample('#C5F2FA',左侧=None)
        self.assertTrue(self.job.checking)
        self.w.visible = False
        self.job.deadline = 0
        self.job.poll()
        self.assertTrue(self.job.deferred)
        self.assertIn('样本',self.job.problem)
        self.w.visible = True
        self.sample('#C5F2FA')
        self.click('稍后')
        self.sample('#C5F2FA')
        self.assertFalse(self.w.palette_dialog.isVisible())

    def test_changed_profile_blocks_exit_and_wrong_readback_is_not_success(self):
        self.w.desktop_profile = lambda: (self.w.meter.home.parent,self.w.meter.data)
        self.assertIn('配置目录',self.job.start('ocean'))
        self.proc.request_exit.assert_not_called()
        self.w.desktop_profile = lambda: (self.w.meter.home,self.w.meter.data)
        self.assertIsNone(self.job.start('ocean'))
        self.proc.exited.return_value = True
        with patch.object(self.job.change,'commit'):
            self.job.poll()
        self.assertIn('保存后回读不一致',self.job.problem)
        self.assertIn('明暗模式',self.job.problem)
        self.launch.assert_called_once()
        self.assertFalse(self.job.checking)

    def test_wrong_window_stale_samples_and_startup_paint_cannot_pass(self):
        self.restart_for_verification('ocean')
        self.job.connected_at += 12
        for _ in range(3):
            self.sample('#000003')
        self.job.connected_at -= 12
        self.w.host = dict(pid=3,hwnd=2)
        for _ in range(3):
            self.sample('#D5F7FC')
        self.assertTrue(self.job.checking)
        self.hint.assert_not_called()
        self.w.set_global_view('off')
        self.assertFalse(self.job.checking)

    def test_old_pid_timeout_and_switch_cancel(self):
        self.w.set_global_view('cosmos')
        self.assertIsNone(self.job.start('cosmos'))
        self.proc.exited.return_value = True
        self.job.poll()
        self.job.poll()
        self.sample('#000003')
        self.assertTrue(self.job.checking)
        self.job.deadline = 0
        self.job.poll()
        self.assertIn('新窗口',self.job.problem)
        self.w.set_global_view('ocean')
        self.assertFalse(self.job.problem)
        self.restart_for_verification('ocean')
        self.w.set_global_view('off')
        self.assertFalse(self.job.timer.isActive())
        self.assertFalse(self.job.checking)

    def test_focus_error_keeps_confirmation_open_and_config_unchanged(self):
        self.w._show_scene_palette()
        dialog = self.w.palette_dialog
        self.proc.request_exit.side_effect = UnsafeFocus
        self.click('应用配色并重启 Codex')
        self.proc.request_exit.assert_called_once_with(int(dialog.winId()))
        self.assertTrue(dialog.isVisible())
        self.assertIn('Ctrl+Q',dialog.status.text())
        self.assertFalse(self.job.timer.isActive())
        self.assertEqual(self.config.read_bytes(),SOURCE)
        self.launch.assert_not_called()

    def test_launch_failure_is_reported_and_backup_kept(self):
        self.assertIsNone(self.job.start('ocean'))
        self.proc.exited.return_value = True
        self.launch.side_effect = OSError
        self.job.poll()
        self.assertTrue(self.backup.exists())
        self.hint.assert_called_once_with('无法重新打开 Codex，请从开始菜单启动。')

    def test_muted_tips_do_not_suppress_explicit_restart_choice(self):
        self.w.display_options['hidden_scene_tips'] = ['cosmos']
        self.w.set_global_view('cosmos', interactive=True)
        self.sample('#d5f7fc')
        self.assertTrue(self.w.palette_dialog.simple)
        self.hint.assert_not_called()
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

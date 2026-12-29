"""Ocean layout, pointer passthrough and global view switching on the Qt HUD."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from global_ocean import OceanFrame, render_ocean
from global_view import client_frame, set_desktop_theme
from native_window import foreground_window, windows_dll


class OceanTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_theme_write_preserves_other_preferences_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'config.toml'
            raw = b'\xef\xbb\xbf[desktop] # UI\r\ncontrast = 60\r\n[other]\r\nvalue=4'
            path.write_bytes(raw)
            set_desktop_theme(path,'dark')
            expected = raw.replace(b'contrast',b'appearanceTheme = "dark"\r\ncontrast')
            self.assertEqual(path.read_bytes(),expected)
            with patch('global_view.QSaveFile') as save:
                set_desktop_theme(path,'dark')
                save.assert_not_called()
            with patch.object(Path,'read_bytes',side_effect=[expected,expected+b'\n# edited']):
                with self.assertRaises(OSError):
                    set_desktop_theme(path,'light')
            self.assertEqual(path.read_bytes(),expected)
            invalid = b'[desktop]\nappearanceTheme = "light"\n[broken'
            path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                set_desktop_theme(path,'dark')
            self.assertEqual(path.read_bytes(),invalid)

    @unittest.skipUnless(os.name=='nt', 'Windows preview menu')
    def test_global_menu_links_only_the_native_mode_when_enabled(self):
        from hud_qt import QtHUDWindow
        from skins import read_preferences
        from PySide6.QtTest import QTest
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            w = QtHUDWindow(home=root/'home', data=root/'data', start_services=False)
            config = w.meter.home/'config.toml'
            config.parent.mkdir(exist_ok=True)
            source = (b'[desktop]\r\nappearanceTheme = "light"  # mine\r\n'
                      b'[desktop.appearanceLightChromeTheme]\r\nsurface = "#D5F7FC"\r\n'
                      b'[desktop.appearanceDarkChromeTheme]\r\nsurface = "#000003"\r\n'
                      b'[other]\r\nappearanceTheme = "light"\r\n')
            config.write_bytes(source)

            def click(label):
                menu = w._build_context_menu()
                view = next(a.menu() for a in menu.actions() if a.text()==w.ui('视图'))
                action = next(a for a in view.actions() if a.text()==w.ui(label))
                view.popup(w.geometry().center())
                self.app.processEvents()
                QTest.mouseClick(view,Qt.LeftButton,pos=view.actionGeometry(action).center())
                view.close()
                menu.deleteLater()

            sea = 'CODEX 全局视图 · 海洋世界（预览）'
            sky = 'CODEX 全局视图 · 星空典藏（预览）'
            link = '联动 Codex 深浅色'
            try:
                w.set_skin('cosmos')
                click(sea)
                self.assertEqual(w.skin,'ocean')
                self.assertEqual(config.read_bytes(),source)
                click(link)
                self.assertTrue(read_preferences(w.preferences_path)['display']['sync_codex_theme'])
                click(sky)
                self.assertEqual(w.skin,'cosmos')
                self.assertEqual(config.read_bytes(),source.replace(b'"light"',b'"dark"',1))
                w.host = dict(hwnd=1,x=0,y=0,width=1200,height=800)
                with patch.object(w.desktop_colors,'sample',return_value=['#d5f7fc']*5):
                    w._check_desktop_theme(w.host)
                    self.assertIsNone(w._theme_check_at)
                    self.assertTrue(w._theme_hint.isVisible())
                    self.assertIn(w.ui('深色') if not w.ui.en else 'Dark',w._theme_hint._text)
                click(sea)
                self.assertEqual(config.read_bytes(),source)
                with patch.object(w.desktop_colors,'sample',return_value=['#d5f7fc']*5):
                    w._check_desktop_theme(w.host)
                    self.assertFalse(w._theme_hint.isVisible())
                click(link)
                click(sky)
                self.assertEqual(config.read_bytes(),source)
                self.assertNotIn('sync_codex_theme',read_preferences(w.preferences_path)['display'])
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_sun_water_sand_and_readable_centre(self):
        for w,h in ((460,320), (1100,740), (1920,1032)):
            with self.subTest(width=w):
                layer = render_ocean(w,h)
                self.assertEqual(layer, render_ocean(w,h))
                # 文字区的水光叠加后仍有限亮，输入区不能被沙床覆盖。
                for y, height in ((.26,.43), (.78,.15)):
                    crop = layer.copy(w//4, int(h*y), w//2, int(h*height))
                    alpha = bytes(crop.constBits())[3::4]
                    self.assertGreater(min(alpha), 0)
                    self.assertLessEqual(max(alpha), 70)
                canvas = QImage(w,h,QImage.Format_RGB32)
                canvas.fill(QColor('#d5f7fc'))
                with QPainter(canvas) as p:
                    p.drawImage(0,0,layer)
                sun = canvas.pixelColor(round(w*.714),min(76,max(52,round(h*.07)))-8)
                water = canvas.pixelColor(w//2,h//2)
                sand = canvas.pixelColor(w//2,h-3)
                self.assertGreater(sun.red(), sun.blue())
                self.assertGreater(water.blue(), water.red())
                self.assertGreater(water.lightness(), 185)
                self.assertGreater(sand.red(), sand.blue())

    @unittest.skipUnless(os.name=='nt', 'Windows preview menu')
    def test_switch_views_restore_saved_skin_and_show_only_relevant_controls(self):
        from hud_qt import QtHUDWindow
        from skins import read_preferences
        with tempfile.TemporaryDirectory() as folder:
            w = QtHUDWindow(home=Path(folder)/'home', data=Path(folder)/'data', start_services=False)
            try:
                w.set_skin('forest')
                before = w.preferences_path.read_bytes()
                for click, expected in (('ocean','ocean'), ('cosmos','cosmos'),
                                        ('ocean','ocean'), ('ocean',None)):
                    menu = w._build_context_menu()
                    view = next(a.menu() for a in menu.actions() if a.text()==w.ui('视图'))
                    actions = {a.text(): a for a in view.actions()}
                    entries = {key: actions[w.ui('CODEX 全局视图 · '+name+'（预览）')]
                               for key,name in [('ocean','海洋世界'),('cosmos','星空典藏')]}
                    self.assertEqual(w.ui('显示星座名称') in actions, w.skin=='cosmos')
                    self.assertEqual([k for k,a in entries.items() if a.isChecked()],
                                     [w.skin] if w.global_view else [])
                    entries[click].trigger()
                    self.assertEqual(w.skin, expected or 'forest')
                    self.assertEqual(bool(w.global_view), bool(expected))
                    self.assertEqual(w.preferences_path.read_bytes(), before)
                    menu.deleteLater()
                w.set_global_view('ocean')
                w.set_scale(1.25)
                self.assertEqual(read_preferences(w.preferences_path)['skin'],'forest')
                w.set_skin('industrial')
                self.assertIsNone(w.global_view)
                self.assertEqual(read_preferences(w.preferences_path)['skin'],'industrial')
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    @unittest.skipUnless(os.name=='nt','Windows click-through')
    def test_school_moves_without_repainting_water_or_intercepting_mouse(self):
        from hud_qt import _qt_host_frame
        host = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        screen = self.app.primaryScreen().availableGeometry()
        host.setGeometry(screen.left()+30, screen.top()+50, 750, 480)
        sea = OceanFrame()
        try:
            host.show()
            self.app.processEvents()
            hwnd = int(host.winId())
            user = windows_dll('user32')
            user.WindowFromPoint.argtypes = [wintypes.POINT]
            user.WindowFromPoint.restype = wintypes.HWND
            initial = foreground_window()
            with patch('global_ocean.motion_allowed',return_value=True):
                for w,h in ((750,480),(600,370)):
                    host.resize(w,h)
                    host.move(host.x()+12,host.y()+7)
                    self.app.processEvents()
                    native = client_frame(dict(hwnd=hwnd,pid=os.getpid()))
                    frame = _qt_host_frame(native,self.app.screens())
                    area = QRect(frame['x'],frame['y'],frame['width'],frame['height'])
                    sea.school.next_at = 0
                    sea.sync(area,hwnd,True)
                    self.app.processEvents()
                    self.assertEqual(sea.geometry(),area)
                    self.assertTrue(sea.school.isVisible())
                    self.assertEqual(sea.water.size(),area.size())
                    self.assertEqual(user.GetWindow(hwnd,3),int(sea.winId()))
                    self.assertEqual(user.GetWindow(int(sea.winId()),3),int(sea.school.winId()))
                    start = sea.school.geometry()
                    with patch('global_ocean.render_ocean',wraps=render_ocean) as redraw:
                        sea.school.timeline.setCurrentTime(sea.school.timeline.duration()//2)
                        self.app.processEvents()
                        self.assertNotEqual(sea.school.geometry(),start)
                        self.assertTrue(area.contains(sea.school.geometry()))
                        redraw.assert_not_called()
                    self.assertEqual(foreground_window(),initial)
                    for layer in (sea,sea.school):
                        flags = user.GetWindowLongPtrW(int(layer.winId()),-20)
                        self.assertEqual(flags & 0x08080020, 0x08080020)
                        self.assertFalse(flags & 8)
                        pt = layer.geometry().center()-area.topLeft()
                        hit = wintypes.POINT(native['x']+round(pt.x()*native['width']/w),
                                             native['y']+round(pt.y()*native['height']/h))
                        self.assertEqual(user.WindowFromPoint(hit),hwnd)
                    sea.sync(area,hwnd,False)
                    self.assertFalse(sea.school.isVisible())
                    self.assertEqual(sea.school.timeline.state(),sea.school.timeline.State.NotRunning)
                sea.sync(None,hwnd,True)
                self.assertFalse(sea.isVisible())
        finally:
            sea.dispose()
            host.close()
            host.deleteLater()
            self.app.sendPostedEvents(None,QEvent.DeferredDelete)

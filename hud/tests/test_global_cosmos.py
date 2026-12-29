"""Native click-through, temporary settings and drawing checks for the Codex preview."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from statistics import median
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QRect, Qt, QEvent
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from global_cosmos import SkyFrame, client_frame, paint_sky
from native_window import foreground_window, windows_dll


class SkyTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_global_black_matches_the_cosmos_panel_on_dark_surface(self):
        from skin_cosmos import shell
        from skins import hud_theme

        panel = QImage(379, 619, QImage.Format_RGB32)
        panel.fill(0xff000003)
        with QPainter(panel) as p:
            shell(p, 379, 619, hud_theme('cosmos'), False, False, (578, 578))
        window = QImage(1920, 1032, QImage.Format_RGB32)
        window.fill(0xff000003)
        with QPainter(window) as p:
            paint_sky(p, 1920, 1032)

        # 分区比较背景，避免星点和底部月面干扰，也能发现局部蓝紫色偏。
        def tone(image, y):
            w, h = image.width(), image.height()
            crop = image.copy(w//4, int(y*h), w//2, h//6)
            pixels = bytes(crop.constBits())
            return [median(pixels[c::4]) for c in range(3)]

        for y in (.20, .40, .60):
            for actual, reference in zip(tone(window, y), tone(panel, y)):
                self.assertLessEqual(abs(actual-reference), 2)

    def test_only_sparse_stars_stand_out_above_the_reading_column(self):
        image = QImage(1920, 1032, QImage.Format_RGB32)
        image.fill(0xff181818)
        with QPainter(image) as p:
            paint_sky(p, image.width(), image.height())
        # 在标题和正文之间检查合成后的亮星，避开边缘装饰。
        sky = image.copy(570, 65, 774, 110)
        green = bytes(sky.constBits())[1::4]
        bright = sum(value > 120 for value in green)
        self.assertGreater(bright, 0)
        self.assertLess(bright, len(green)//1000)

    def test_faint_stars_cover_sidebar_reading_column_and_composer(self):
        for width, height in ((480,340), (1100,740), (1920,1032)):
            image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            with QPainter(image) as p:
                paint_sky(p,width,height)
            # 侧栏星点之间应完全透出原生背景，正文和输入区保留微光。
            for name, x, y, w, h in (('sidebar', .05, .34, .11, .22),
                                      ('text', .30, .20, .40, .48),
                                      ('input', .32, .78, .42, .12)):
                with self.subTest(zone=name, size=(width,height)):
                    crop = image.copy(int(width*x), int(height*y), int(width*w), int(height*h))
                    alpha = bytes(crop.constBits())[3::4]
                    floor = min(alpha)
                    if name == 'sidebar':
                        self.assertGreater(alpha.count(0), len(alpha)*.90)
                    else:
                        self.assertGreater(floor, 0)
                    self.assertLessEqual(max(alpha), 85 if name == 'sidebar' else 64)
                    self.assertGreater(sum(a > floor+9 for a in alpha), len(alpha)//1500)
            # 底部仍有星空，不能出现连续的月面或亮边。
            bottom = image.copy(width//4, height-8, width//2, 8)
            alpha = bytes(bottom.constBits())[3::4]
            self.assertGreater(min(alpha), 0)
            self.assertLess(max(alpha), 50)

    def test_random_passes_are_spaced_and_stable_during_motion(self):
        sky = SkyFrame()
        meteor = sky.meteor
        meteor.rng.seed(79)
        passes = []
        try:
            for now in range(0, 1800, 60):
                meteor._start_pass(now)
                delay = meteor.next_at-now
                self.assertTrue(22 <= delay <= 48)
                passes.append((meteor.x, meteor.y, meteor.rightward, meteor.span, meteor.slope,
                               meteor.scale_factor, meteor.brightness, meteor.timeline.duration(), delay))
                meteor.stop()
            for values in zip(*passes):
                self.assertGreater(len(set(values)), 1)
            self.assertEqual({int(y*3) for _,y,*_ in passes}, {0,1,2})
        finally:
            sky.dispose()
            self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    @unittest.skipUnless(os.name == 'nt','Windows client area')
    def test_native_input_visibility_reposition_and_restore(self):
        from hud_qt import _qt_host_frame
        host = QWidget(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowDoesNotAcceptFocus)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        screen = self.app.primaryScreen().availableGeometry()
        host.setGeometry(screen.left()+50,screen.top()+60,740,476)
        sky = SkyFrame()
        try:
            host.show()
            self.app.processEvents()
            hwnd = int(host.winId())
            owner = dict(hwnd=hwnd,pid=os.getpid())
            self.assertIsNone(client_frame(dict(owner,pid=os.getpid()+1)))
            previous = foreground_window()
            user = windows_dll('user32')
            user.WindowFromPoint.argtypes = [wintypes.POINT]
            user.WindowFromPoint.restype = wintypes.HWND
            with patch('global_cosmos.motion_allowed',return_value=True):
                meteor = sky.meteor
                meteor.rng.seed(17)
                meteor.next_at = 0
                for width, height in ((740,476), (612,391)):
                    host.resize(width,height)
                    host.move(host.x()+10, host.y()+10)
                    self.app.processEvents()
                    native = client_frame(owner)
                    local = _qt_host_frame(native, self.app.screens())
                    area = QRect(local['x'],local['y'],local['width'],local['height'])
                    sky.sync(area, hwnd, True)
                    path = meteor.geometry()
                    sky.sync(area, hwnd, True)
                    self.assertEqual(path, meteor.geometry())
                    self.app.processEvents()
                    self.assertEqual(sky.geometry(), area)
                    self.assertTrue(meteor.isVisible())
                    self.assertTrue(area.contains(meteor.geometry()))
                    self.assertEqual(previous, foreground_window())
                    self.assertEqual(user.GetWindow(hwnd, 3), int(sky.winId()))
                    self.assertEqual(user.GetWindow(int(sky.winId()), 3), int(meteor.winId()))
                    for window in (sky,meteor):
                        handle = int(window.winId())
                        flags = user.GetWindowLongPtrW(handle,-20)
                        self.assertEqual(flags & 0x08080020, 0x08080020)
                        self.assertFalse(flags & 8)
                    for x,y in ((4,25), (native['width']//2,9),(12,native['height']-4),
                                (native['width']//2,native['height']//2),
                                (native['width']//2,native['height']*4//5)):
                        self.assertEqual(user.WindowFromPoint(wintypes.POINT(native['x']+x,native['y']+y)),hwnd)
                meteor.timeline.setCurrentTime(meteor.timeline.duration()//2)
                frame = meteor.grab().toImage().convertToFormat(QImage.Format_ARGB32)
                self.assertGreater(max(bytes(frame.constBits())[3::4]), 50)
                sky.sync(area, hwnd, False)
                self.assertFalse(meteor.isVisible())
                self.assertEqual(meteor.timeline.state(), meteor.timeline.State.NotRunning)
                sky.sync(area, hwnd, True)
                self.assertFalse(meteor.isVisible())
                host.showMinimized()
                self.app.processEvents()
                self.assertIsNone(client_frame(owner))
                sky.suspend()
                self.assertFalse(sky.isVisible())
        finally:
            sky.dispose()
            host.close()
            host.deleteLater()
            self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    @unittest.skipUnless(os.name == 'nt','Windows client area')
    def test_menu_preview_never_saves_the_temporary_skin(self):
        from hud_qt import QtHUDWindow
        from skins import read_preferences
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            w=QtHUDWindow(home=Path(folder)/'home',data=Path(folder)/'data',start_services=False)
            try:
                w.set_skin('ocean')
                before=w.preferences_path.read_bytes()
                for opening in (True,False):
                    menu=w._build_context_menu()
                    submenu=next(a.menu() for a in menu.actions() if a.text()==w.ui('视图'))
                    act=next(a for a in submenu.actions() if 'Codex' in a.text() or 'CODEX' in a.text())
                    self.assertEqual(act.isChecked(),not opening)
                    act.trigger()
                    self.assertEqual(w.skin,'cosmos' if opening else 'ocean')
                    self.assertEqual(w.preferences_path.read_bytes(),before)
                    menu.deleteLater()
                w.set_skin('industrial')
                w.set_global_sky(True)
                w.set_scale(1.25)
                self.assertEqual(read_preferences(w.preferences_path)['skin'],'industrial')
                w.set_skin('forest')
                self.assertIsNone(w.global_sky)
                self.assertEqual(read_preferences(w.preferences_path)['skin'],'forest')
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

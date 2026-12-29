"""Contrast, host settings and opt-in palette controls for global scenes."""
from concurrent.futures import Future
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from global_cosmos import paint_sky
from global_ocean import render_ocean
from global_view import PALETTES, sample_regions, sample_surface, surface_matches, surface_style, theme_code
from hud_model import display_options
from hud_qt import QtHUDWindow
from skins import read_preferences


class SceneAdaptationTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_region_samples_account_for_sky_glow_and_ocean_highlights(self):
        width,height = 960,610
        bounds = dict(x=-1000,y=10,width=width,height=height)
        def pixels(points,allowed,*,require_foreground,with_positions=False):
            result = []
            for x,y in points:
                color = image.pixelColor(x-bounds['x'],y-bounds['y']).name()
                result.append((x,y,color) if with_positions else color)
            return result
        for scene,wrong in [('cosmos','#181818'),('ocean','#FFFFFF')]:
            if scene == 'ocean':
                layer = render_ocean(width,height)
            else:
                layer = QImage(width,height,QImage.Format_ARGB32_Premultiplied)
                layer.fill(Qt.transparent)
                with QPainter(layer) as p:
                    paint_sky(p,width,height,timestamp=1798563975)
            for bad_edges in (False,True):
                image = QImage(width,height,QImage.Format_RGB32)
                image.fill(QColor(PALETTES[scene]['surface']))
                with QPainter(image) as p:
                    if bad_edges:
                        p.fillRect(0,0,width,40,QColor(wrong))
                        p.fillRect(0,0,160,height,QColor(wrong))
                    p.drawImage(0,0,layer)
                colors = sample_regions(SimpleNamespace(sample=pixels),1,bounds,layer)
                self.assertEqual({k for k,v in colors.items() if not surface_matches(scene,v)},
                                 {'左侧','顶部'} if bad_edges else set())

    @unittest.skipUnless(os.name=='nt','Windows global themes')
    def test_default_independence_restart_and_explicit_off(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for ui, scene, next_ui, next_scene in (
                    ('ocean','ocean','forest','cosmos'),
                    ('forest','cosmos','industrial','off'),
                    ('industrial','off','ocean','ocean')):
                w = QtHUDWindow(home=root/'home',data=root/'data',start_services=False)
                try:
                    self.assertEqual((w.skin,w.global_theme),(ui,scene))
                    self.assertEqual(bool(w.global_view),scene!='off')
                    layer = w.global_view
                    w.set_skin(next_ui)
                    self.assertIs(w.global_view,layer)
                    w.set_global_view(next_scene)
                    self.assertEqual(w.skin,next_ui)
                    self.assertEqual(w.global_theme,next_scene)
                finally:
                    w.close()
                    w.meter.db.close()
                    w.deleteLater()
                    self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_surface_ranges_and_hysteresis(self):
        for color, expected in (('#000003','black'),('#181818','gray'),('#787878','mid'),
                                ('#d5f7fc','light'),('#ffffff','light')):
            self.assertEqual(surface_style(color), expected)
        self.assertEqual(surface_style('#919191','light'), 'light')
        self.assertEqual(surface_style('#989898','mid'), 'mid')

    def test_recommended_colors_match_before_and_after_real_scene_compositing(self):
        for width,height in ((480,320),(1920,1032)):
            for scene,wrong in (('cosmos',('#101010','#000036')),('ocean',('#FFFFFF','#F6F6F6','#E6E6E6'))):
                for color in (PALETTES[scene]['surface'], *wrong):
                    with self.subTest(width=width,scene=scene,color=color):
                        image = QImage(width,height,QImage.Format_RGB32)
                        image.fill(QColor(color))
                        self.assertEqual(surface_matches(scene,color),color not in wrong)
                        with QPainter(image) as p:
                            if scene == 'cosmos':
                                paint_sky(p,width,height,timestamp=1798563975,style=surface_style(color))
                            else:
                                p.drawImage(0,0,render_ocean(width,height))
                        desktop = SimpleNamespace(sample=lambda points,*a,**kw:
                                                  [image.pixelColor(x,y).name() for x,y in points])
                        measured = sample_surface(desktop,1,dict(x=0,y=0,width=width,height=height))
                        self.assertEqual(surface_matches(scene,measured),color not in wrong,measured)

    @unittest.skipUnless(os.name=='nt','Windows global themes')
    def test_wrong_colour_waits_then_starts_without_reselecting(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            w = QtHUDWindow(home=root/'home',data=root/'data',start_services=False)
            try:
                frame = dict(x=0,y=0,width=1100,height=740)
                w.host = dict(frame,hwnd=1)
                w.visible = w.app_active = True
                w.set_skin('forest')
                for scene,wrong,matched in (('cosmos','#D5F7FC','#000003'),('ocean','#000003','#D5F7FC')):
                    w.set_global_view(scene)
                    w._scene_host = 1
                    def sample(color):
                        w._surface_task = Future()
                        w._surface_task.set_result(color)
                        w._theme_check_at = float('inf')
                        w._sync_global_view()
                    with patch('hud_qt.client_frame',return_value=frame), \
                            patch.object(w.global_view,'sync') as show, \
                            patch.object(w.global_view,'suspend') as pause, \
                            patch.object(w,'_theme_message') as hint:
                        sample(wrong)
                        sample(wrong)
                        self.assertFalse(w._scene_ready())
                        self.assertEqual(hint.call_count,1)
                        self.assertTrue(pause.called)
                        show.assert_not_called()
                        sample(matched)
                        self.assertTrue(w._scene_ready())
                        self.assertEqual(w.skin,'forest')
                        show.assert_called_once()
                        self.assertEqual(w.global_theme,scene)
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_scenes_are_distinct_without_changing_the_underlying_surface(self):
        def sky(style, color):
            image = QImage(960,600,QImage.Format_RGB32)
            image.fill(QColor(color))
            with QPainter(image) as p:
                paint_sky(p,960,600,timestamp=1798551000,style=style)
            return image

        def dots(image, threshold, sign):
            crop = image.copy(288,144,390,240)
            return sum((v-threshold)*sign>0 for v in bytes(crop.constBits())[1::4])

        pale = sky('light','#ffffff')
        self.assertGreater(dots(pale,230,-1),dots(sky('black','#ffffff'),230,-1)+100)
        self.assertLess(dots(pale,230,-1),390*240*.12)
        dark = sky('gray','#181818')
        self.assertGreater(dots(dark,46,1),dots(sky('black','#181818'),46,1))
        day, night = (render_ocean(960,600,night=n) for n in (False, True))
        self.assertNotEqual(day, night)
        self.assertLess(night.pixelColor(480,290).red(),day.pixelColor(480,290).red())
        self.assertLessEqual(night.pixelColor(480,500).alpha(),60)

    def test_theme_codes_are_separate_and_contain_only_preset_data(self):
        self.assertNotIn('sync_codex_theme',display_options({'sync_codex_theme':True}))
        for skin,variant in (('cosmos','dark'),('ocean','light')):
            prefix, raw = theme_code(skin).split(':',1)
            self.assertEqual(prefix,'codex-theme-v1')
            token = json.loads(raw)
            self.assertEqual(token['variant'],variant)
            self.assertEqual(token['codeThemeId'],'codex')
            for key in ('ink','surface','accent'):
                self.assertEqual(token['theme'][key],PALETTES[skin][key])
            self.assertEqual(token['theme']['fonts'],{'ui':None,'code':None})
            self.assertEqual(theme_code(skin),prefix+':'+raw)

    @unittest.skipUnless(os.name=='nt','Windows preview menu')
    def test_global_theme_menu_never_writes_host_or_copies_without_click(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            w = QtHUDWindow(home=root/'home', data=root/'data', start_services=False)
            config = w.meter.home/'config.toml'
            config.parent.mkdir(exist_ok=True)
            source = b'[desktop]\r\nappearanceTheme = "light" # user choice\r\n'
            config.write_bytes(source)

            def click(label):
                menu = w._build_context_menu()
                parent = next(a.menu() for a in menu.actions() if a.text()==w.ui('外观主题'))
                view = next(a.menu() for a in parent.actions() if a.text()==w.ui('Codex 全局主题'))
                action = next(a for a in view.actions() if a.text()==w.ui(label))
                view.popup(w.geometry().center())
                self.app.processEvents()
                QTest.mouseClick(view,Qt.LeftButton,pos=view.actionGeometry(action).center())
                view.close()
                menu.deleteLater()

            try:
                w.set_skin('forest')
                w.display_options['sync_codex_theme'] = True
                with patch.object(QApplication,'clipboard') as clipboard, patch('qt_dialogs.QDesktopServices.openUrl') as open_url:
                    for skin, label in (('cosmos','星空典藏'),('ocean','海洋世界')):
                        clipboard.reset_mock()
                        open_url.reset_mock()
                        click(label)
                        self.assertEqual(w.global_theme,skin)
                        self.assertEqual(w.skin,'forest')
                        click('全局主题配色…')
                        dialog = w.palette_dialog
                        self.assertTrue(dialog.isVisible())
                        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
                        def press(text):
                            button = next(b for b in dialog.findChildren(QPushButton) if b.text()==w.ui(text))
                            QTest.mouseClick(button, Qt.LeftButton)
                        clipboard.assert_not_called()
                        open_url.assert_not_called()
                        self.assertFalse(dialog.mute.isChecked())
                        if skin=='cosmos':
                            dialog.mute.click()
                        press(PALETTES[skin]['surface'])
                        clipboard.return_value.setText.assert_called_once_with(PALETTES[skin]['surface'])
                        clipboard.reset_mock()
                        press('复制主题代码')
                        clipboard.return_value.setText.assert_called_once_with(theme_code(skin))
                        press('打开 Codex 设置…')
                        self.assertEqual(open_url.call_args.args[0].toString(),'codex://settings')
                        self.assertEqual(config.read_bytes(),source)
                    click('关闭')
                    self.assertIsNone(w.global_view)
                    self.assertEqual(w.skin,'forest')
                self.assertEqual(read_preferences(w.preferences_path)['display']['hidden_scene_tips'],['cosmos'])
                config.unlink()
                w.set_global_view('ocean')
                w.set_global_view('cosmos')
                self.assertFalse(config.exists())
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

    def test_background_sampling_is_throttled_and_discards_stale_results(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            w = QtHUDWindow(home=root/'home', data=root/'data', start_services=False)
            try:
                w.set_global_view('cosmos')
                w.host = dict(hwnd=1,x=0,y=0,width=1200,height=800)
                first,second = Future(),Future()
                with patch.object(w.log_pool,'submit',side_effect=[first,second]) as submit, \
                        patch.object(w,'_theme_message') as hint:
                    w._check_scene_background(w.host)
                    w.host = dict(w.host,hwnd=2)
                    w._check_scene_background(w.host)
                    first.set_result('#000003')
                    second.set_result('#ffffff')
                    for _ in range(5):
                        w._check_scene_background(w.host)
                    self.assertEqual(submit.call_count,2)
                    self.assertEqual(w._scene_style,'light')
                    self.assertEqual(hint.call_count,1)
            finally:
                w.close()
                w.meter.db.close()
                w.deleteLater()
                self.app.sendPostedEvents(None,QEvent.DeferredDelete)

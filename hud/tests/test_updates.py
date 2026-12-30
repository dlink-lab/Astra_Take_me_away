"""Exercise the real updater with signed synthetic manifests and local streams."""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release
import updates
from release_fixtures import NEXT_MAJOR, NEXT_MINOR, NEXT_PATCH, SignedChannel


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.manifest = SignedChannel(self).manifest

    def test_packaged_versions_and_readme_match_the_application(self):
        hud = Path(release.__file__).parent
        for path in (hud/'plugin.json', hud/'.codex-plugin'/'plugin.json'):
            with self.subTest(path=path):
                self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['version'], release.VERSION)
        banner = next(s for s in (hud.parent/'README.md').read_text(encoding='utf-8').splitlines()
                      if s.startswith('**Windows x64**'))
        self.assertTrue(banner.endswith(' v' + release.VERSION), banner)
        root_license = (hud.parent/'LICENSE').read_text(encoding='utf-8')
        self.assertTrue(root_license.startswith('MIT License\n'))
        self.assertEqual(root_license, (hud/'LICENSE').read_text(encoding='utf-8'))

    def test_only_newer_stable_builds(self):
        for version in ('0.0.0', release.VERSION):
            self.assertIsNone(updates.verify(self.manifest(version)))
        for version in (NEXT_PATCH, NEXT_MINOR, NEXT_MAJOR):
            with self.subTest(version=version):
                self.assertEqual(updates.verify(self.manifest(version))['version'], version)
        for version in (NEXT_PATCH+'-beta', '2.0', '01.1.0', 'v'+NEXT_MAJOR):
            with self.subTest(version=version), self.assertRaises(ValueError):
                updates.verify(self.manifest(version))

    def test_beta_discovery_filters_releases_and_verifies_exact_signed_tag(self):
        version = NEXT_PATCH+'-beta.10'
        def row(v, **extra):
            info = dict(tag_name='v'+v, prerelease=True, draft=False, target_commitish='Beta',
                        assets=[dict(name=release.MANIFEST), dict(name=release.filename(v))])
            return dict(info, **extra)
        listing = json.dumps([
            row(NEXT_MAJOR+'-beta.1', target_commitish='main'), row(NEXT_MINOR+'-beta.1', draft=True),
            row(NEXT_MINOR+'-beta.2', assets=[]), row(NEXT_MAJOR+'-beta.2', prerelease=False),
            row(NEXT_MAJOR+'-beta.3', tag_name='v../bad'), row(version), row(NEXT_PATCH+'-beta.9')
        ]).encode()
        signed = self.manifest(version, channel='Beta')
        with patch('updates.urlopen', side_effect=[BytesIO(self.manifest(release.VERSION)),
                                                  TimeoutError(), BytesIO(listing), BytesIO(signed)]) as fetch:
            item = updates.check(beta=True)
        self.assertEqual(item['version'], version)
        self.assertEqual(item['channel'], 'Beta')
        self.assertEqual(fetch.call_args_list[-1].args[0].full_url,
                         f'{release.BASE}/download/v{version}/{release.MANIFEST}')
        with self.assertRaises(ValueError):
            updates.verify(signed)
        for bad in (self.manifest(version), self.manifest(version, channel='stable'),
                    self.manifest(NEXT_MAJOR+'-beta.1',channel='Beta')):
            with self.assertRaises(ValueError):
                updates.verify(bad, beta_version=version)
        altered=json.loads(signed)
        altered['release']['size']+=1
        with self.assertRaisesRegex(ValueError, '签名'):
            updates.verify(json.dumps(altered), beta_version=version)

    def test_delta_only_beta_uses_installed_version_and_skips_unusable_releases(self):
        from update_panel import download_label
        old = NEXT_PATCH+'-beta.2'
        version = NEXT_PATCH+'-beta.3'
        newer = NEXT_PATCH+'-beta.10'
        def delta(source, target):
            return {'from':source, 'file':release.delta_filename(source,target),
                    'size':4_300_000, 'sha256':'a'*64}
        def row(v, *files):
            return dict(tag_name='v'+v, prerelease=True, draft=False, target_commitish='Beta',
                        assets=[dict(name=name) for name in (release.MANIFEST, *files)])
        wanted = delta(old, version)
        other = delta(release.VERSION, version)
        # beta.2 的签名清单包含完整包元数据，线上只有增量附件。
        signed = self.manifest(version, channel='Beta', size=40_000_000, deltas=[other, wanted])
        rows = [row(newer, delta('1.0.0', newer)['file']), row(version, wanted['file'], other['file'])]
        with patch.object(release, 'VERSION', old):
            with patch('updates._read', side_effect=[json.dumps(rows), signed]) as read:
                result, _ = updates._beta(old)
                self.assertEqual(read.call_count, 2)
                self.assertEqual(result['delta'], wanted)
                self.assertTrue(result['delta_only'])
                self.assertEqual(download_label(result), '增量更新 4.30 MB')
            with patch('updates._read', return_value=json.dumps([row(version, other['file'])])):
                self.assertIsNone(updates._beta(old)[0])
            wrong = self.manifest(newer, channel='Beta', delta_only=True, deltas=[delta('1.0.0', newer)])
            rows[0] = row(newer, delta(old,newer)['file'])
            with patch('updates._read', side_effect=[json.dumps(rows), wrong, signed]):
                self.assertEqual(updates._beta(old)[0]['delta'], wanted)
            with patch('updates._read', side_effect=[json.dumps(rows[1:]), signed.replace(b'4300000', b'4300001')]):
                with self.assertRaisesRegex(ValueError, '签名'):
                    updates._beta(old)

    def test_beta_users_keep_stable_updates_without_downgrading(self):
        version = NEXT_PATCH+'-beta.3'
        row = dict(tag_name='v'+version, prerelease=True, draft=False, target_commitish='Beta',
                   assets=[dict(name=release.MANIFEST), dict(name=release.filename(version))])
        for response in (BytesIO(self.manifest(version,channel='Beta')), TimeoutError()):
            requests = [BytesIO(self.manifest(NEXT_PATCH)),response]
            if isinstance(response,TimeoutError):
                requests.append(BytesIO(json.dumps([row]).encode()))
            with patch('updates.urlopen',side_effect=requests) as fetch:
                self.assertEqual(updates.check(beta=True)['version'],NEXT_PATCH)
                self.assertEqual(fetch.call_count,len(requests))
        with patch.object(release,'VERSION', version):
            self.assertIsNone(updates.verify(self.manifest(version,channel='Beta'),beta_version=version))
            self.assertEqual(updates.verify(self.manifest(NEXT_PATCH))['version'],NEXT_PATCH)
            with patch('updates.urlopen',return_value=BytesIO(self.manifest('1.0.0'))) as fetch:
                self.assertIsNone(updates.check())
                fetch.assert_called_once()

    def test_numeric_version_order_across_digit_boundary(self):
        with patch.object(release, 'VERSION', '1.0.9'):
            self.assertIsNone(updates.verify(self.manifest('1.0.8')))
            self.assertIsNone(updates.verify(self.manifest('1.0.9')))
            self.assertEqual(updates.verify(self.manifest('1.0.10'))['version'], '1.0.10')

    def test_signature_owner_filename_and_size(self):
        tampered = json.loads(self.manifest())
        tampered['release']['version'] = NEXT_MAJOR
        with self.assertRaisesRegex(ValueError, '签名'):
            updates.verify(json.dumps(tampered))
        for short in ('', 'AQ=='):
            broken = dict(json.loads(self.manifest()), signature=short)
            with self.assertRaisesRegex(ValueError, '签名无效'):
                updates.verify(json.dumps(broken))
        for fields in [dict(repo='wrong/source'), dict(file='../other.exe'),
                       dict(file=release.filename(NEXT_MINOR)), dict(size=-1), dict(size=0),
                       dict(size=1024**3), dict(sha256='')]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                updates.verify(self.manifest(**fields))

    def test_check_verifies_the_public_channel_before_advertising_an_update(self):
        with patch('updates.urlopen', return_value=BytesIO(self.manifest())) as fetch:
            item = updates.check()
        request = fetch.call_args.args[0]
        self.assertEqual(request.full_url, f'{release.BASE}/latest/download/{release.MANIFEST}')
        self.assertEqual(request.get_header('Cache-control'), 'no-cache')
        self.assertEqual(item['version'], NEXT_PATCH)
        bad = json.loads(self.manifest())
        bad['release']['sha256'] = '0'*64
        with patch('updates.urlopen', return_value=BytesIO(json.dumps(bad).encode())), self.assertRaisesRegex(ValueError, '签名'):
            updates.check()
        with patch('updates.urlopen', return_value=BytesIO(self.manifest(release.VERSION))):
            self.assertIsNone(updates.check())

    def test_delta_is_signed_smaller_and_only_for_exact_installed_version(self):
        from update_panel import download_label
        full = b'full' * 300
        asset = {'from':release.VERSION, 'file':release.delta_filename(release.VERSION, NEXT_PATCH),
                 'size':500, 'sha256':'a'*64}
        manifest = self.manifest(content=full, delta=asset)
        item = updates.verify(manifest)
        self.assertEqual(item['delta'], asset)
        self.assertTrue(download_label(item).startswith('增量更新'))
        with patch.object(release, 'VERSION', '1.0.0'):
            self.assertNotIn('delta', updates.verify(manifest))
        for bad in (None, [], {}, dict(asset, file='../patch.exe'), dict(asset, sha256='bad'),
                    dict(asset, size=True), dict(asset, size=0), dict(asset, size=len(full))):
            with self.subTest(delta=bad):
                fallback = updates.verify(self.manifest(content=full, delta=bad))
                self.assertNotIn('delta', fallback)
                self.assertTrue(download_label(fallback).startswith('完整更新'))
        changed = json.loads(manifest)
        changed['release']['delta']['size'] += 1
        with self.assertRaisesRegex(ValueError, '签名'):
            updates.verify(json.dumps(changed))

    def test_multi_source_selects_only_own_signed_delta_across_channels(self):
        target = NEXT_PATCH + '-beta.2'
        first, second = release.VERSION, NEXT_PATCH + '-beta.1'
        def delta(source, size):
            return {'from': source, 'file': release.delta_filename(source, target),
                    'size': size, 'sha256': 'a'*64}
        legacy, extra = delta(first, 700), delta(second, 400)
        def manifest(other):
            return self.manifest(target, size=1000, channel='Beta', delta=legacy, deltas=[legacy, other])
        raw = manifest(extra)
        for source, expected in ((first, legacy), (second, extra), ('1.0.0', None)):
            with self.subTest(source=source), patch.object(release, 'VERSION', source):
                item = updates.verify(raw, beta_version=target)
                self.assertEqual(item.get('delta'), expected)
                self.assertNotIn('deltas', item)
        with patch.object(release, 'VERSION', second):
            for bad in (dict(extra, file='../bad.exe'), dict(extra, size=1000), dict(extra, sha256='!')):
                self.assertNotIn('delta', updates.verify(manifest(bad), beta_version=target))
            changed = json.loads(raw)
            changed['release']['deltas'][1]['size'] += 1
            with self.assertRaisesRegex(ValueError, '签名'):
                updates.verify(json.dumps(changed), beta_version=target)
            stable = dict(extra, file=release.delta_filename(second, NEXT_PATCH))
            self.assertEqual(updates.verify(self.manifest(NEXT_PATCH, size=900, deltas=[stable]))['delta'], stable)

    def test_display_size_follows_selected_package(self):
        from update_panel import download_label
        asset = {'from':release.VERSION, 'file':release.delta_filename(release.VERSION, NEXT_PATCH),
                 'size':6_000_000, 'sha256':'a'*64}
        item = updates.verify(self.manifest(size=71_440_000, delta=asset))
        self.assertEqual(download_label(item), '增量更新 6.00 MB')
        self.assertEqual(item['file'], release.filename(NEXT_PATCH))
        item.pop('delta')
        self.assertEqual(download_label(item), '完整更新 71.44 MB')

    def test_check_reports_missing_release_and_preserves_network_failures(self):
        with patch('updates.urlopen', side_effect=HTTPError('local', 404, 'missing', {}, None)), \
                self.assertRaisesRegex(ValueError, '未发布'):
            updates.check()
        for error in (TimeoutError(), HTTPError('local', 503, 'unavailable', {}, None)):
            with self.subTest(error=error), patch('updates.urlopen', side_effect=error), self.assertRaises(type(error)) as failure:
                updates.check()
            self.assertIs(failure.exception, error)


class StaticChannelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sign = SignedChannel(self).manifest
        self.current = self.sign(release.VERSION)
        self.version = NEXT_PATCH+'-beta.3'
        self.beta = self.delta(self.version)

    def delta(self, version, source=None):
        source = source or release.VERSION
        part = dict(file=release.delta_filename(source,version),size=42,sha256='a'*64)
        part['from'] = source
        return self.sign(version,channel='Beta',delta_only=True,deltas=[part])

    def check(self):
        return updates.check(beta=True,cache_dir=self.root)

    def test_normal_path_no_api_and_stable_fallback(self):
        with patch('updates._read',side_effect=[self.current,self.beta]) as fetch:
            item = self.check()
            self.assertEqual(item['delta']['from'],release.VERSION)
            self.assertEqual(fetch.call_args_list[1].args[0],release.CHANNEL_BASE+'/beta.json')
            self.assertEqual(fetch.call_count,2)
        with patch('updates._read',side_effect=[TimeoutError(),self.sign(NEXT_PATCH)]) as fetch:
            self.assertEqual(updates.check()['version'],NEXT_PATCH)
            self.assertEqual(fetch.call_args.args[0],release.CHANNEL_BASE+'/stable.json')
        with patch('updates._read',return_value=self.current) as fetch:
            self.assertIsNone(updates.check(cache_dir=self.root))
            self.assertEqual(fetch.call_count,1)

    def test_limits_survive_restart_and_do_not_block_static_checks(self):
        for code,headers in ((403,{'X-RateLimit-Remaining':'0','X-RateLimit-Reset':'5000'}),
                             (429,{'Retry-After':'4000'})):
            with self.subTest(code=code),tempfile.TemporaryDirectory() as folder:
                self.root=Path(folder)
                limit=HTTPError('api',code,'limited',headers,None)
                with patch('updates.time.time',return_value=1000), \
                        patch('updates._read',side_effect=[self.current,TimeoutError(),limit]):
                    with self.assertRaisesRegex(ValueError,'限流'):
                        self.check()
                with patch('updates.time.time',return_value=4999), \
                        patch('updates._read',side_effect=[self.current,TimeoutError()]) as fetch:
                    with self.assertRaisesRegex(ValueError,'限流'):
                        self.check()
                    self.assertEqual(fetch.call_count,2)
                with patch('updates.time.time',return_value=4999), \
                        patch('updates._read',side_effect=[self.current,self.beta]):
                    self.assertEqual(self.check()['version'],self.version)
                with patch('updates.time.time',return_value=5001), \
                        patch('updates._read',side_effect=[self.current,TimeoutError(),b'[]',self.beta]) as fetch:
                    self.assertTrue(self.check()['_cached'])
                    self.assertIn(release.RELEASES_API,fetch.call_args_list[2].args[0])
                    self.assertIn('/download/v'+self.version+'/',fetch.call_args.args[0])

    def test_offline_and_stale_sources_preserve_only_verified_newer_version(self):
        with patch('updates._read',side_effect=[self.current,self.beta]):
            self.check()
        older=self.delta(NEXT_PATCH+'-beta.2')
        for source in ([self.current,older,TimeoutError()], [TimeoutError()]*5):
            with patch('updates._read',side_effect=source):
                cached=self.check()
                self.assertTrue(cached['_cached'])
                self.assertEqual(cached['version'],self.version)
        path=self.root/'update-channel'/'beta.json'
        path.write_bytes(path.read_bytes().replace(b'a'*64,b'b'*64))
        with patch('updates._read',side_effect=TimeoutError()):
            with self.assertRaises(TimeoutError):
                self.check()

    def test_corrupt_static_data_cannot_offer_an_installer(self):
        for raw in (self.beta.replace(b'a'*64,b'b'*64),self.sign(NEXT_PATCH),b'[]'):
            with patch('updates._read',side_effect=[self.current,raw]),self.assertRaises(ValueError):
                self.check()
        self.assertFalse((self.root/'update-channel'/'beta.json').exists())

    def test_missing_source_uses_compatible_api_release(self):
        older=NEXT_PATCH+'-beta.2'
        row=dict(tag_name='v'+older,prerelease=True,draft=False,target_commitish='Beta',
                 assets=[dict(name=release.MANIFEST),dict(name=release.delta_filename(release.VERSION,older))])
        with patch('updates._read',side_effect=[self.current,self.delta(self.version,'1.0.0'),
                                              json.dumps([row]),self.delta(older)]):
            self.assertEqual(self.check()['version'],older)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=folder))
        self.payload = b'MZ' + b'x' * (512 * 1024)
        self.item = updates.verify(SignedChannel(self).manifest(content=self.payload))
        self.path = Path(folder)/release.APP_ID/'updates'/self.item['file']
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'previous')

    def test_download_pins_verified_version_and_replaces_only_after_validation(self):
        progress = []
        def observe(percent):
            self.assertEqual(self.path.read_bytes(), b'previous')
            progress.append(percent)
        with patch('updates.urlopen', return_value=BytesIO(self.payload)) as fetch:
            target = updates.download(self.item, observe)
        self.assertEqual(fetch.call_args.args[0], f'{release.BASE}/download/v{NEXT_PATCH}/{self.path.name}')
        self.assertEqual(progress, [99, 100])
        self.assertEqual(target, self.path)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), self.item['sha256'])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_retry_reuses_only_verified_cache(self):
        self.path.write_bytes(self.payload)
        progress = []
        with patch('updates.urlopen', side_effect=AssertionError('network on valid cache')):
            self.assertEqual(updates.download(self.item, progress.append), self.path)
        self.assertEqual(progress, [100])
        self.path.write_bytes(b'!' + self.payload[1:])
        with patch('updates.urlopen', return_value=BytesIO(self.payload)) as fetch:
            self.assertEqual(updates.download(self.item, progress.append).read_bytes(), self.payload)
            fetch.assert_called_once()

    def test_truncated_oversized_corrupt_and_interrupted_downloads_leave_no_residue(self):
        class Interrupted(BytesIO):
            def read(self, n):
                if self.tell():
                    raise ConnectionResetError('interrupted')
                return super().read(n)
        for stream, error in [(BytesIO(self.payload[:-1]), ValueError),
                              (BytesIO(self.payload+b'!'), ValueError),
                              (BytesIO(b'!'+self.payload[1:]), ValueError),
                              (Interrupted(self.payload), ConnectionResetError)]:
            with self.subTest(error=error, size=len(stream.getvalue())):
                with patch('updates.urlopen', return_value=stream), self.assertRaises(error):
                    updates.download(self.item, lambda _: None)
                self.assertEqual(self.path.read_bytes(), b'previous')
                self.assertEqual(list(self.path.parent.iterdir()), [self.path])


class TestDriverLoopbackTests(unittest.TestCase):
    """在日常单测中覆盖安装器回环测试驱动，防止设置窗控件变更到打包后才暴露。"""

    def test_delta_only_no_full_fallback_on_http_or_install_failure(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from update_panel import Settings, REQUIRE_FULL
        version = NEXT_PATCH+'-beta.3'
        delta = {'from':release.VERSION, 'file':release.delta_filename(release.VERSION,version),
                 'size':123, 'sha256':'a'*64}
        manifest = SignedChannel(self).manifest(version, channel='Beta', delta_only=True, deltas=[delta])
        item = updates.verify(manifest, beta_version=version, assets={delta['file'],release.MANIFEST})
        dialog = Mock(working=False, hud=SimpleNamespace(closed=False,beta_updates=True))
        with patch('update_panel.Thread') as start, patch('updates.download',side_effect=TimeoutError) as download:
            Settings.run(dialog, item)
            self.assertIsNone(dialog.full_fallback)
            start.call_args.kwargs['target']()
            self.assertEqual(download.call_args.args[0],dict(delta,version=version))
            self.assertIn('下载失败', dialog.result.emit.call_args.args[1])
            dialog.installer.poll.return_value = REQUIRE_FULL
            Settings.monitor_install(dialog)
            dialog.use_full.assert_not_called()
            dialog.finish.assert_called_once()

    def test_only_pre_switch_delta_failure_retries_with_verified_full_package(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from update_panel import Settings, REQUIRE_FULL
        item = updates.verify(SignedChannel(self).manifest(size=71_000_000))
        for code in (REQUIRE_FULL, 8, 2, 3, 20, 21, 22, 23, 24, 25, 26):
            with self.subTest(code=code):
                dialog = Mock()
                dialog.hud = SimpleNamespace(closed=False, auto_probe=SimpleNamespace(running=False, queue=[]),
                                             _watch_dialog=None, update_available=None)
                dialog.installer.poll.return_value = code
                dialog.full_fallback = item
                dialog.use_full.side_effect = lambda: Settings.use_full(dialog)
                Settings.monitor_install(dialog)
                if code == REQUIRE_FULL:
                    dialog.run.assert_called_once_with(item, fallback=True)
                    Settings.monitor_install(dialog)
                    self.assertEqual(dialog.run.call_count, 1)
                else:
                    dialog.run.assert_not_called()
                self.assertIsNone(dialog.full_fallback)
                dialog.finish.assert_called_once()
                from ui_language import english
                message = dialog.finish.call_args.args[1]
                self.assertIn(f'· {code}\n', message)
                self.assertTrue(english(message).replace('·', '').isascii())
                if code == 3:
                    self.assertIn('登记', message)

    def test_loopback_driver_switches_language_theme_and_advertises_verified_update(self):
        import importlib.util
        import time
        if not importlib.util.find_spec('PySide6'):
            self.skipTest('PySide6 not installed')
        from PySide6.QtCore import QEvent, QLocale
        from PySide6.QtWidgets import QApplication
        from hud_qt import QtHUDWindow
        from update_panel import Settings

        installer_dir = Path(__file__).resolve().parents[2] / 'installer'
        spec = importlib.util.spec_from_file_location('astra_test_driver', installer_dir / 'test_driver.py')
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)

        app = QApplication.instance() or QApplication([])
        channel = SignedChannel(self)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fake_capture = root / 'AstraCapture.exe'
            fake_capture.write_bytes(b'MZ')
            with patch('ui_language.QLocale.system', return_value=QLocale('zh_CN')), \
                    patch.object(driver, 'capture_command', return_value=('bundled', [str(fake_capture)])):
                hud = QtHUDWindow(home=root / 'home', data=root / 'data', start_services=False)
                try:
                    hud.resident = True
                    hud.install_reason = '安装抽检'
                    with patch.object(Settings, 'check_if_due'):
                        hud.settings_dialog = Settings(hud)
                    hud.settings_dialog.timer.stop()
                    hud.settings_dialog.show()
                    app.processEvents()
                    driver.observe(hud, root)
                    hud.settings_dialog.poll_state.stop()
                    tick = hud.settings_dialog.poll_state.timeout.emit

                    tick()
                    state = json.loads((root / 'state.json').read_text(encoding='utf-8'))
                    self.assertEqual(state['version'], release.VERSION)
                    self.assertTrue(state['capture'] and state['modelbank'] and state['encoder'] and state['dubias'])
                    self.assertTrue(state['offline_rates'])
                    self.assertEqual(state['pending_probe'], '安装抽检')

                    (root / 'click.txt').write_text('english', encoding='utf-8')
                    tick()
                    (root / 'click.txt').write_text('theme', encoding='utf-8')
                    tick()
                    state = json.loads((root / 'state.json').read_text(encoding='utf-8'))
                    self.assertEqual((state['language'], state['theme']), ('en', 'forest'))

                    with patch('updates.urlopen', return_value=BytesIO(channel.manifest(NEXT_PATCH))):
                        (root / 'click.txt').write_text('refresh', encoding='utf-8')
                        tick()
                        deadline = time.monotonic() + 5
                        while hud.settings_dialog.working and time.monotonic() < deadline:
                            app.processEvents()
                            time.sleep(0.02)
                        app.processEvents()
                        tick()

                    state = json.loads((root / 'state.json').read_text(encoding='utf-8'))
                    self.assertEqual(state['available']['version'], NEXT_PATCH)
                    self.assertTrue(state['installer'])
                    self.assertIn(f'v{NEXT_PATCH}', state['status'])
                finally:
                    if hud.settings_dialog:
                        hud.settings_dialog.close()
                        hud.settings_dialog.deleteLater()
                    hud.meter.db.close()
                    hud.close()
                    hud.deleteLater()
                    app.sendPostedEvents(None, QEvent.DeferredDelete)

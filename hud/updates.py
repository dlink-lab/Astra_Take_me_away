"""Fetch signed GitHub release metadata and stage a verified Windows x64 installer."""
import base64
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nacl.exceptions import BadSignatureError as InvalidSignature
from nacl.signing import VerifyKey

import release
from local_io import write_json_atomic
from packaging.version import Version


def canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('ascii')


def verify(raw, *, beta_version=None, assets=None):
    try:
        manifest = json.loads(raw)
        item = manifest['release']
        if not isinstance(item, dict):
            raise ValueError
        key = VerifyKey(base64.b64decode(release.PUBLIC_KEY))
        signature = base64.b64decode(manifest['signature'], validate=True)
        if len(signature) != 64:
            raise InvalidSignature
        key.verify(canonical(item), signature)
        version = item['version']
        if beta_version is None:
            valid = release.STABLE_VERSION.fullmatch(version) and item.get('channel', 'stable') == 'stable'
        else:
            valid = (release.BETA_VERSION.fullmatch(version) and version == beta_version
                     and item.get('channel') == release.BETA_BRANCH)
        # 先验签，再交叉检查 GitHub 实际附件。beta.2 的完整包仅在清单中保留了元数据。
        standard = release.filename(version)
        delta_only = beta_version is not None and (item.get('delta_only') is True or
                     'file' not in item or (assets is not None and standard not in assets))
        if not valid or item['repo'] != release.REPOSITORY:
            raise ValueError
        if not delta_only and not (item['file'] == standard and type(item['size']) is int
                and 0 < item['size'] <= 512 * 1024**2 and re.fullmatch('[a-f0-9]{64}', item['sha256'])):
            raise ValueError
        # 验签后再选择本机可用的包。旧清单只有 delta，另一频道的来源也必须精确匹配。
        sources = item.pop('deltas', None)
        candidates = [item.pop('delta', None)]
        if isinstance(sources, list):
            candidates.extend(sources)
        for delta in candidates:
            if (isinstance(delta, dict) and delta.get('from') == release.VERSION
                    and delta.get('file') == release.delta_filename(release.VERSION, version)
                    and (assets is None or delta['file'] in assets)
                    and type(delta.get('size')) is int and 0 < delta['size'] <= 512 * 1024**2
                    and (delta_only or delta['size'] < item['size'])
                    and isinstance(delta.get('sha256'), str) and re.fullmatch('[a-f0-9]{64}', delta['sha256'])):
                item['delta'] = delta
                break
        if delta_only:
            if 'delta' not in item:
                return None
            item['delta_only'] = True
    except InvalidSignature as exc:
        raise ValueError('发布签名无效，已阻止更新') from exc
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError('发布清单或平台不匹配') from exc
    return item if Version(version) > Version(release.VERSION) else None


def _read(url, limit):
    request = Request(url, headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache',
                                    'User-Agent': 'Astra-Take-me-away/' + release.VERSION})
    with urlopen(request, timeout=12) as response:
        return response.read(limit)


def _stable():
    try:
        raw = _read(f'{release.BASE}/latest/download/{release.MANIFEST}', 16384)
    except (OSError, HTTPException) as exc:
        try:
            raw = _read(f'{release.CHANNEL_BASE}/stable.json', 16384)
        except (OSError, HTTPException):
            if isinstance(exc, HTTPError) and exc.code == 404:
                raise ValueError('尚未发布公开版本，或更新地址不可用') from exc
            raise exc
    return verify(raw), raw


def _beta(current, cache=None):
    # GitHub discovery is advisory. Only our signed manifest can authorize a download.
    rows = _release_list(cache)
    if not isinstance(rows, list):
        raise ValueError('发布清单或平台不匹配')
    minimum = Version(current)
    candidates = []
    for row in rows:
        if not (isinstance(row, dict) and row.get('draft') is False and row.get('prerelease') is True
                and row.get('target_commitish') == release.BETA_BRANCH):
            continue
        tag = row.get('tag_name')
        if not isinstance(tag, str) or not tag.startswith('v') or not release.BETA_VERSION.fullmatch(tag[1:]):
            continue
        version = tag[1:]
        if Version(version) <= minimum:
            continue
        assets = row.get('assets')
        if not isinstance(assets, list):
            continue
        names = {a['name'] for a in assets if isinstance(a, dict) and isinstance(a.get('name'), str)}
        if release.MANIFEST in names and (release.filename(version) in names or
                                         release.delta_filename(release.VERSION, version) in names):
            candidates.append((version, names))
    # 最新内测可能只覆盖部分来源，继续寻找本机可安装的最高版本。
    for candidate, names in sorted(candidates, key=lambda row: Version(row[0]), reverse=True):
        raw = _read(f'{release.BASE}/download/v{candidate}/{release.MANIFEST}', 16384)
        item = verify(raw, beta_version=candidate, assets=names)
        if item:
            return item, raw
    return None, None


def _save(path, value):
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, value)
    except OSError:
        # 缓存不可写时仍允许本次已验签的更新。
        pass


def _release_list(cache):
    # 限流只影响 API，不阻挡静态清单或用户手动重查。
    path = cache / 'api-retry.json' if cache else None
    now = time.time()
    if path and path.is_file():
        try:
            until = json.loads(path.read_bytes())
        except (ValueError, OSError):
            until = None
        if type(until) in (int, float) and until > now:
            raise ValueError('GitHub 暂时限流，请稍后重试')
    try:
        return json.loads(_read(release.RELEASES_API+'?per_page=30', 2*1024**2))
    except HTTPError as exc:
        if exc.code in (403, 429):
            headers = exc.headers or {}
            retry = headers.get('Retry-After', '')
            reset = headers.get('X-RateLimit-Reset', '')
            until = now + 120
            if reset.isdigit() and headers.get('X-RateLimit-Remaining') == '0':
                until = max(until, int(reset))
            if retry.isdigit():
                until = max(until, now + int(retry))
            elif retry:
                try:
                    until = max(until, parsedate_to_datetime(retry).timestamp())
                except (TypeError, ValueError, OverflowError):
                    pass
            _save(path, until)
            raise ValueError('GitHub 暂时限流，请稍后重试') from exc
        raise


def _signed_beta(raw):
    # 文件中的版本只用于核对签名，未通过验证前不拼接下载地址。
    try:
        version = json.loads(raw)['release']['version']
        if not isinstance(version, str) or not release.BETA_VERSION.fullmatch(version):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('发布清单或平台不匹配') from exc
    return verify(raw, beta_version=version), version


def _discover_beta(minimum, cache):
    try:
        raw = _read(f'{release.CHANNEL_BASE}/beta.json', 16384)
    except (OSError, HTTPException):
        pass
    else:
        item, version = _signed_beta(raw)
        if Version(version) <= Version(minimum):
            return None, None
        if item:
            return item, raw
    # 最新内测缺少当前基线时，再找其他已发布的适用版本。
    return _beta(minimum, cache)


def _channel(beta, minimum, cache):
    path = cache / ('beta.json' if beta else 'stable.json') if cache else None
    previous = None
    if path and path.is_file():
        try:
            raw = path.read_bytes()
            previous = _signed_beta(raw)[0] if beta else verify(raw)
        except (OSError, ValueError):
            pass
    error = None
    try:
        item, raw = _discover_beta(minimum, cache) if beta else _stable()
    except (OSError, HTTPException, ValueError) as exc:
        error, item = exc, None
    if previous and (not item or Version(previous['version']) > Version(item['version'])):
        # 列表过期或网络失败时，用已验签的版本号直查对应 Release。
        version = previous['version']
        try:
            direct = _read(f'{release.BASE}/download/v{version}/{release.MANIFEST}', 16384)
            confirmed = verify(direct, beta_version=version if beta else None)
            if confirmed and confirmed['version'] == version:
                return dict(confirmed, _cached=True)
        except (OSError, HTTPException, ValueError):
            pass
        return dict(previous, _cached=True)
    if error:
        raise error
    if item and previous != item:
        _save(path, json.loads(raw))
    return item


def check(beta=False, *, cache_dir=None):
    cache = Path(cache_dir) / 'update-channel' if cache_dir else None
    if not beta:
        return _channel(False, release.VERSION, cache)
    try:
        stable = _channel(False, release.VERSION, cache)
    except (OSError, HTTPException, ValueError):
        candidate = _channel(True, release.VERSION, cache)
        if candidate:
            return candidate
        raise
    try:
        candidate = _channel(True, stable['version'] if stable else release.VERSION, cache)
    except (OSError, HTTPException, ValueError):
        if stable:
            return stable
        raise
    return max((x for x in (stable,candidate) if x), key=lambda x: Version(x['version']), default=None)


def download(item, progress):
    url = f"{release.BASE}/download/v{item['version']}/{item['file']}"
    directory = Path(os.environ['LOCALAPPDATA']) / release.APP_ID / 'updates'
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / item['file']
    # 安装失败后重试仍以当前签名清单为准。仅复用大小和摘要均匹配的普通文件。
    if not destination.is_symlink() and destination.is_file() and destination.stat().st_size == item['size']:
        with destination.open('rb') as cached:
            if hashlib.file_digest(cached, 'sha256').hexdigest() == item['sha256']:
                progress(100)
                return destination
    digest = hashlib.sha256()
    total = 0
    with tempfile.NamedTemporaryFile(dir=directory, suffix='.part', delete=False) as temp:
        part = Path(temp.name)
    try:
        with urlopen(url, timeout=30) as response, part.open('wb') as output:
            while block := response.read(512 * 1024):
                total += len(block)
                if total > item['size']:
                    raise ValueError('安装包大小不符')
                digest.update(block)
                output.write(block)
                progress(int(total * 100 / item['size']))
        if total != item['size'] or digest.hexdigest() != item['sha256']:
            raise ValueError('安装包 SHA-256 校验失败，已阻止安装')
        part.replace(destination)
        return destination
    finally:
        part.unlink(missing_ok=True)

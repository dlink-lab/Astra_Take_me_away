"""Fetch signed GitHub release metadata and stage a verified Windows x64 installer."""
import base64
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nacl.exceptions import BadSignatureError as InvalidSignature
from nacl.signing import VerifyKey

import release


def canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('ascii')


def verify(raw, *, beta_version=None, assets=None):
    from packaging.version import Version
    try:
        manifest = json.loads(raw)
        item = manifest['release']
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
        return verify(_read(f'{release.BASE}/latest/download/{release.MANIFEST}', 16384))
    except HTTPError as exc:
        if exc.code == 404:
            raise ValueError('尚未发布公开版本，或更新地址不可用') from exc
        raise


def _beta(current):
    from packaging.version import Version
    # GitHub discovery is advisory. Only our signed manifest can authorize a download.
    rows = json.loads(_read(release.RELEASES_API + '?per_page=30', 2 * 1024**2))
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
            return item
    return None


def check(beta=False):
    if not beta:
        return _stable()
    # A missing channel must not suppress a verified update from the other channel.
    try:
        stable = _stable()
    except (OSError, HTTPException, ValueError):
        candidate = _beta(release.VERSION)
        if candidate:
            return candidate
        raise
    try:
        return _beta(stable['version'] if stable else release.VERSION) or stable
    except (OSError, HTTPException, ValueError):
        if stable:
            return stable
        raise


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

"""Fetch signed GitHub release metadata and stage a verified Windows x64 installer."""
import base64
import hashlib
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


def verify(raw):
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
        if not (re.fullmatch(r'(?:0|[1-9]\d{0,3})(?:\.(?:0|[1-9]\d{0,3})){2}', version)
                and item['repo'] == release.REPOSITORY and item['file'] == release.filename(version)
                and type(item['size']) is int and 0 < item['size'] <= 512 * 1024**2
                and re.fullmatch('[a-f0-9]{64}', item['sha256'])):
            raise ValueError
        # 完整包始终保留。增量字段也在签名内，必须精确匹配本机版本才能使用。
        delta = item.get('delta')
        if not (isinstance(delta, dict) and delta.get('from') == release.VERSION
                and delta.get('file') == release.delta_filename(release.VERSION, version)
                and type(delta.get('size')) is int and 0 < delta['size'] < item['size']
                and isinstance(delta.get('sha256'), str) and re.fullmatch('[a-f0-9]{64}', delta['sha256'])):
            item.pop('delta', None)
    except InvalidSignature as exc:
        raise ValueError('发布签名无效，已阻止更新') from exc
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError('发布清单或平台不匹配') from exc
    return item if Version(version) > Version(release.VERSION) else None


def check():
    try:
        request = Request(f'{release.BASE}/latest/download/{release.MANIFEST}',
                          headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})
        with urlopen(request, timeout=12) as response:
            return verify(response.read(16384))
    except HTTPError as exc:
        if exc.code == 404:
            raise ValueError('尚未发布公开版本，或更新地址不可用') from exc
        raise


def download(item, progress):
    url = f"{release.BASE}/download/v{item['version']}/{item['file']}"
    directory = Path(os.environ['LOCALAPPDATA']) / release.APP_ID / 'updates'
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / item['file']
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

"""Offline test channel. Only use temporary keys and versions relative to this checkout."""
import base64
import hashlib
import json
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import release
import updates


major, minor, patch_number = map(int, release.VERSION.split('.'))
NEXT_PATCH = f'{major}.{minor}.{patch_number + 1}'
NEXT_MINOR = f'{major}.{minor + 1}.0'
NEXT_MAJOR = f'{major + 1}.0.0'


class SignedChannel:
    def __init__(self, case):
        self.key = Ed25519PrivateKey.generate()
        public = base64.b64encode(self.key.public_key().public_bytes_raw()).decode('ascii')
        case.enterContext(patch.object(release, 'PUBLIC_KEY', public))

    def manifest(self, version=NEXT_PATCH, content=b'local test installer', **extra):
        item = dict(version=version, file=release.filename(version), repo=release.REPOSITORY,
                    size=len(content), sha256=hashlib.sha256(content).hexdigest())
        item.update(extra)
        signature = self.key.sign(updates.canonical(item))
        return json.dumps(dict(release=item, signature=base64.b64encode(signature).decode('ascii'))).encode()

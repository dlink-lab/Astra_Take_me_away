"""Publish a checked release draft and refresh the public signed update feeds."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'hud'))
import release
import updates

REF = 'refs/heads/update-channel'


def git(*args, data=None):
    return subprocess.check_output(['git', *args], input=data, cwd=ROOT).strip().decode()


def api(endpoint, *args):
    return json.loads(subprocess.check_output(
        ['gh', 'api', 'repos/'+release.REPOSITORY+'/'+endpoint, *args], cwd=ROOT))


def validate(row, raw):
    """只接受签名、标签、频道和全部附件一致的清单。"""
    beta = row['prerelease']
    version = row['tag_name'].removeprefix('v')
    if row['tag_name'] != 'v'+version or row['target_commitish'] != ('Beta' if beta else 'main'):
        raise ValueError('Unexpected release target')
    updates.verify(raw, beta_version=version if beta else None)
    item = json.loads(raw)['release']
    if item['version'] != version or len(raw) >= 16384:
        raise ValueError('Unexpected manifest version or length')
    deltas = item.get('deltas', [])
    if beta and (item.get('delta_only') is not True or not deltas
                 or item.get('compat_from') != [d['from'] for d in deltas]):
        raise ValueError('Expected a delta-only beta')
    expected = {release.MANIFEST: (len(raw), hashlib.sha256(raw).hexdigest())}
    for part in [item, *deltas]:
        name = release.filename(version) if part is item else release.delta_filename(part['from'], version)
        if part['file'] != name or name in expected:
            raise ValueError('Unexpected or duplicate installer')
        expected[name] = (part['size'], part['sha256'])
    actual = {a['name']: (a['size'], a['digest']) for a in row['assets'] if a['state']=='uploaded'}
    if len(row['assets']) != len(expected) or actual != {
            name: (size,'sha256:'+digest) for name,(size,digest) in expected.items()}:
        raise ValueError('Release asset mismatch')
    return version


def publish(draft_id, version):
    beta = bool(release.BETA_VERSION.fullmatch(version))
    if not beta and not release.STABLE_VERSION.fullmatch(version):
        raise ValueError('Invalid version')
    endpoint = f'releases/{draft_id}'
    row = api(endpoint)
    if not row['draft'] or row['tag_name'] != 'v'+version or row['prerelease'] != beta:
        raise ValueError('Wrong draft')
    target = 'Beta' if beta else 'main'
    ref = 'refs/heads/'+target
    if git('ls-remote','origin',ref).split()[0] != git('rev-parse','HEAD'):
        raise ValueError('Build commit and remote target differ')
    if git('ls-remote','origin','refs/tags/v'+version):
        raise ValueError('Release tag already exists')
    path = ROOT/'installer/dist'/('beta' if beta else 'stable')/version/release.MANIFEST
    validate(row, path.read_bytes())
    result = api(endpoint,'--method','PATCH','-F','draft=false','-F',f'prerelease={str(beta).lower()}',
                 '-f','target_commitish='+target,'-f',f'make_latest={str(not beta).lower()}')
    print('Published',result['html_url'],flush=True)
    if result['draft'] or git('ls-remote','origin','refs/tags/v'+version).split()[0] != git('rev-parse','HEAD'):
        raise ValueError('Unexpected public tag')


def refresh(required=None):
    stable = api('releases/latest')
    rows = api('releases?per_page=100')
    candidates = [r for r in rows if not r['draft'] and r['prerelease']
                  and r['target_commitish']=='Beta' and r['tag_name'].startswith('v')
                  and release.BETA_VERSION.fullmatch(r['tag_name'][1:])]
    selected = {'stable.json': stable}
    if candidates:
        selected['beta.json'] = max(candidates,key=lambda r:Version(r['tag_name'][1:]))
    if required and not any(r['tag_name']=='v'+required for r in selected.values()):
        raise ValueError('New release is not yet listed. Retry --sync.')

    # 直接构造只含公开清单的 Git 树，不切换开发分支，也不暂存工作区内容。
    remote = git('ls-remote','origin',REF)
    parent = []
    if remote:
        git('fetch','--no-tags','origin',REF)
        head = git('rev-parse','FETCH_HEAD')
        old = set(git('ls-tree','--name-only',head).splitlines())
        if not old.issubset(selected):
            raise ValueError('Refusing to drop existing files')
        parent = ['-p',head]
    lines = []
    for name,row in sorted(selected.items()):
        tag = row['tag_name']
        raw = updates._read(f'{release.BASE}/download/{tag}/{release.MANIFEST}',16384)
        version = validate(row,raw)
        blob = git('hash-object','-w','--stdin',data=raw)
        if parent and name in old:
            previous = json.loads(git('show',head+':'+name))['release']['version']
            if Version(version) < Version(previous):
                raise ValueError('Refusing to downgrade '+name)
            if version == previous and blob != git('rev-parse',head+':'+name):
                raise ValueError('Same-version manifest changed')
        lines.append(f'100644 blob {blob}\t{name}\n')
        print(name,version,blob)
    tree = git('mktree',data=''.join(lines).encode())
    if parent and git('rev-parse',head+'^{tree}') == tree:
        print('Channels already current')
        return
    commit = git('commit-tree',tree,*parent,'-m','同步已发布的 Windows 更新清单')
    git('push','origin',commit+':'+REF)
    print('update-channel',commit)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--sync',action='store_true')
    action.add_argument('--publish-draft', nargs=2, metavar=('ID','VERSION'))
    args = parser.parse_args()
    if git('remote','get-url','--push','origin') not in (
            release.HOMEPAGE,release.HOMEPAGE+'.git','git@github.com:'+release.REPOSITORY+'.git'):
        parser.error('Unexpected origin')
    if args.publish_draft:
        publish(*args.publish_draft)
    refresh(args.publish_draft[1] if args.publish_draft else None)

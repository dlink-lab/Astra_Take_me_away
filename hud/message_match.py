"""按需为同名本机会话建立仅在内存存活的可见消息索引。"""
import json
from pathlib import Path
import re
import time

from backports import zstd
from catalog import local_rollout, open_rollout, plain_path
from routing import normalized

_MARKUP = re.compile(r'^(?:#{1,6}|[-*+]|[0-9]{1,3}[.)])\s+')
_TEXT = re.compile(r'[^\W\d_]', re.UNICODE)
_TYPES = re.compile(rb'"type"\s*:\s*"(session_meta|event_msg|response_item)"')


def line_keys(text):
    # 完整行匹配，排除短寒暄、纯数字、重复符号和大段代码。
    for line in text.splitlines():
        if not 12 <= len(line) <= 4096:
            continue
        value = normalized(_MARKUP.sub('', line.strip()).replace('**', '').replace('\x60', ''))
        if 12 <= len(value) <= 512 and len(set(value)) >= 8 and _TEXT.search(value):
            yield len(value), hash(value)


def messages(payload):
    kind = payload.get('type')
    if kind == 'item_completed':
        item = payload.get('item') or {}
        if item.get('type') in ('UserMessage', 'userMessage', 'user_message'):
            for part in item.get('content') or []:
                if part.get('type') == 'text':
                    yield True, part.get('text')
        elif item.get('type') == 'AgentMessage' and item.get('phase') == 'final_answer':
            for part in item.get('content') or []:
                yield False, part.get('text')
    elif kind == 'user_message':
        yield True, payload.get('message')
    elif kind in ('task_complete', 'task_completed', 'turn_complete', 'turn_completed'):
        yield False, payload.get('last_agent_message')
    elif kind == 'message' and payload.get('role') == 'assistant' and payload.get('phase') == 'final_answer':
        for part in payload.get('content') or []:
            yield False, part.get('text')


def index_file(path, ident, previous):
    """追加时只读增量，末尾半行留到下次，压缩文件不产生明文副本。"""
    stat = path.stat()
    stamp = stat.st_ino, stat.st_size, stat.st_mtime_ns
    if previous and previous[0] == stamp:
        return previous
    offset, keys = 0, {}
    if (previous and path.suffix != '.zst' and previous[0][0] == stat.st_ino
            and previous[0][1] < stat.st_size):
        offset, keys = previous[1], previous[2].copy()
    with open_rollout(path) as stream:
        if offset:
            stream.seek(offset)
        owner = bool(offset)
        for raw in stream:
            if not raw.endswith(b'\n'):
                break
            offset += len(raw)
            head = _TYPES.search(raw[:256])
            if not head:
                continue
            if head[1] != b'session_meta' and not any(tag in raw[:1024] for tag in (
                    b'item_completed', b'user_message', b'task_complet', b'turn_complet', b'"assistant"')):
                continue
            obj = json.loads(raw)
            p = obj.get('payload') or {}
            if obj.get('type') == 'session_meta':
                if p.get('id') != ident:
                    raise ValueError('会话归属不符')
                owner = True
                continue
            if not owner or p.get('thread_id', ident) != ident:
                continue
            for user, text in messages(p):
                if not isinstance(text, str) or text.startswith(('<', '# AGENTS.md')):
                    continue
                for key in line_keys(text):
                    keys[key] = user or keys.get(key, False)
    if not owner:
        raise ValueError('无法确认会话归属')
    return stamp, offset, keys


def build_index(home, group, cache):
    result, updated = {}, {}
    try:
        for ident, names in group:
            paths = {}
            for name in names:
                filename = local_rollout(home, name, compressed=True)
                if filename and Path(filename).is_file():
                    path = Path(filename)
                    paths[plain_path(path)] = path
            if not paths:
                return {}, {}
            for path in paths.values():
                key = ident, path
                item = index_file(path, ident, cache.get(key))
                updated[key] = item
                for token, is_user in item[2].items():
                    # 分支前共享的历史或模板不能区分两个会话。
                    if token in result and result[token][0] != ident:
                        result[token] = (None, False)
                    else:
                        result[token] = (ident, is_user or result.get(token, (None, False))[1])
    except (OSError, ValueError, EOFError, zstd.ZstdError, AttributeError, TypeError, RecursionError):
        return {}, {}
    return result, updated


class MessageMatch:
    def __init__(self, home):
        self.home = home
        self.group = self.pending = None
        self.index, self.cache = {}, {}
        self.refresh = 0

    def match(self, candidates, lines, pool):
        # 大批同名后台任务不能触发全库扫描。常规唯一标题不进入这里。
        if not 2 <= len(candidates) <= 12:
            return set()
        visible = {key for line in lines for key in line_keys(line)}
        if not visible:
            return set()
        group = tuple(sorted((row['id'], tuple(row.get('files', ()))) for row in candidates))
        if self.pending and self.pending.done():
            self.index, self.cache = self.pending.result()
            self.pending = None
        if not self.pending and (group != self.group or time.monotonic() >= self.refresh):
            if group != self.group:
                self.group, self.index, self.cache = group, {}, {}
            self.refresh = time.monotonic() + 3
            self.pending = pool.submit(build_index, self.home, group, self.cache)
        if group != self.group or not self.index:
            return set()
        hits, strong = {}, set()
        for key in visible:
            ident, user = self.index.get(key, (None, False))
            if ident:
                hits[ident] = hits.get(ident, 0) + 1
                if user or key[0] >= 32:
                    strong.add(ident)
        if len(hits) > 1:
            return set(hits)
        return strong | {ident for ident, count in hits.items() if count >= 2}

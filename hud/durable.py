"""Durable 只读元数据。仅在打开选择器或明确选择文件时读取，不保存正文。"""
import json
import math
from pathlib import Path
import time

from accounts import timestamp
from routing import UUID

LIMIT = 256 * 1024


def _text(value):
    return ' '.join(value.split())[:160] if isinstance(value, str) else ''


def _timestamp(value):
    if isinstance(value, str):
        value = timestamp(value)
    if type(value) not in (int, float) or not 0 < value < 10**14 or not math.isfinite(value):
        return None
    stamp = value / 1000 if value > 10**11 else value
    if stamp > time.time() + 300:
        return None
    return stamp


def read_snapshot(filename):
    path = Path(filename)
    if not path.is_absolute() or path.drive.startswith('\\\\') or not path.is_file():
        raise ValueError('path')
    with path.open('rb') as stream:
        data = stream.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError('size')
    rows = json.loads(data.decode('utf-8-sig'))
    if isinstance(rows, dict):
        rows = rows.get('threads')
    if not isinstance(rows, list):
        raise ValueError('list')
    entries = {}
    for row in rows:
        if not isinstance(row, dict) or row.get('hostId') != 'durable':
            continue
        ident = row.get('id') or row.get('threadId')
        if not isinstance(ident, str) or not UUID.fullmatch(ident):
            continue
        turn = row.get('turn')
        if not isinstance(turn, dict):
            turn = row
        title = _text(row.get('title')) or _text(row.get('name'))
        alias = _text(row.get('alias')) or _text(row.get('projectAlias'))
        project = _text(row.get('project')) or _text(row.get('cwd')).replace('\\','/').rstrip('/').split('/')[-1]
        elapsed = turn.get('durationMs')
        if elapsed is None:
            elapsed = row.get('lastTurnDurationMs')
        entry = dict(name=alias or title or project or ident[:8], aliases=[title, alias], project=project,
                     model=_text(row.get('model')), effort=_text(row.get('reasoningEffort')),
                     updated=_timestamp(row.get('updatedAt')) or _timestamp(turn.get('startedAt')) or _timestamp(row.get('lastTurnStartedAt')),
                     duration=elapsed if type(elapsed) is int and 0 <= elapsed < 10**12 else None)
        key = ident.lower()
        if key not in entries or (entry['updated'] or 0) >= (entries[key]['updated'] or 0):
            entries[key] = entry
    if not entries:
        raise ValueError('no durable entries')
    return entries

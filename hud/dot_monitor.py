"""把当前会话的日志、独立抽检和明确取样的回复并列核对。只触发本地计分。"""
from collections import OrderedDict
import json
import time

from astra_watch import watch_turn
from auto_probe import Probe, Turn
from dubias_local import Detection, PROBE_COUNT, RejectedSample
from local_io import write_json_atomic


def scope(watch):
    return (watch.get('probe_model'), watch.get('current_effort'), watch.get('provider'))


def recent_samples(tail, watch):
    """仅访问有取样题的轮次。按真实结束时间向前找，来源变化时不拼接。"""
    model, effort, provider = scope(watch)
    if (not model or not effort or not provider or provider == '?' or tail.read_warning
            or watch['state'] not in ('aligned', 'persistent') or watch.get('models') != model):
        return []
    fingerprints = set(watch.get('fingerprints', ()))
    rows = sorted(((tail.turns[k].end, k) for k in tail.dot_turns if tail.turns[k].end is not None),
                  reverse=True)
    result = []
    numbers = set()
    for end, ident in rows:
        row = tail.turns[ident]
        if not row.complete or row.failed or row.completion_conflict or not row.number_sample or not row.start:
            continue
        if len(row.questions) != 1 or row.dot_tool or row.clock.calls:
            continue
        candidate = watch_turn(tail, ident)
        if scope(candidate) != (model, effort, provider):
            break
        if candidate['state'] not in ('aligned', 'persistent') or candidate['models'] != model:
            break
        fingerprints.update(row.fingerprints)
        if len(fingerprints) > 1:
            break
        text = row.number_sample['text']
        if text not in numbers:
            numbers.add(text)
            result.append((ident, end, row.number_sample))
            if len(result) == PROBE_COUNT:
                break
    return result[::-1]


def ranked_result(score, size, model):
    if score['used'] != size:
        return dict(status='invalid')
    rows = score['ranked']
    name, confidence = rows[0]
    result = dict(status='partial', winner=name, ranking=[r[0] for r in rows])
    if size == PROBE_COUNT and confidence is not None:
        # 沿用 Astra 的收录、共用候选、置信度和领先差门槛。不会写入独立抽检历史。
        check = Probe(Turn('', '', 0, False), 'Dot', target=model, winner=name, used=size,
                      confidence=confidence, runner_up=rows[1][1] if len(rows)>1 else None,
                      target_stats=score['target_stats'], covered=score['covered'])
        result.update(status=check.signal, confidence=confidence, reason=check.decision_block)
    return result


def compare(watch, latest, direct):
    state = watch.get('state')
    if state in ('reroute', 'conflict', 'mismatch', 'fingerprint', 'mixed', 'changed'):
        return '日志有变化'
    if state not in ('aligned', 'persistent'):
        return '等待日志'
    if latest and latest.signal == 'mismatch':
        return '抽检有差异'
    signal = direct.get('status')
    if signal == 'mismatch':
        return '取样有差异'
    if signal in ('invalid', 'error', 'uncertain'):
        return '取样待核对'
    if signal == 'partial':
        return '样本不足'
    if signal == 'match':
        if not latest or latest.signal == 'idle':
            return '待独立抽检'
        if latest.signal != 'match':
            return '抽检待核对'
        if latest.source.effort != watch.get('current_effort'):
            return '同型号 · 不同档'
        return '三项相符'
    if latest and latest.signal == 'uncertain':
        return '抽检待核对'
    return '计分中' if signal == 'pending' else '待直接取样'


class DotMonitor:
    def __init__(self, directory, demo=False):
        self.path = directory/'dot-monitor.json'
        self.demo = demo
        self.enabled = not demo
        if not demo and self.path.exists():
            try:
                self.enabled = json.loads(self.path.read_text(encoding='utf-8'))['enabled'] is True
            except (OSError, ValueError, TypeError, KeyError):
                self.enabled = False
        self.reset()

    def configure(self, enabled):
        if not self.demo:
            write_json_atomic(self.path, {'enabled':enabled})
            self.enabled = enabled
            self.reset()

    def reset(self):
        self.close()
        self.cache = OrderedDict()
        self.job = self.selection = self.context = None
        self.samples = []
        self.view = {}

    def close(self):
        if getattr(self, 'task', None):
            self.task.close()
        self.task = None

    def _finish(self):
        if not self.task:
            return
        try:
            if self.task.proc.poll() is None:
                if time.monotonic() - self.task.start < 45:
                    return
                value = dict(status='error')
            else:
                value = ranked_result(self.task.read(), len(self.job[-1]), self.job[1][0])
        except RejectedSample:
            value = dict(status='invalid')
        except (OSError, ValueError):
            value = dict(status='error')
        self.close()
        self._save(self.job, value)
        self.job = None

    def _save(self, key, value):
        self.cache[key] = value
        if len(self.cache) > 32:
            self.cache.popitem(last=False)

    def poll(self, host, watch, latest):
        self._finish()
        tail = host.tail
        if (not self.enabled or not watch.get('turn') or not tail or tail.session != host.thread
                or host.loading or host.error or not host.follow or host.confirmed_thread != host.thread):
            self.view = {}
            return
        lock = host.read_locks.get(host.thread)
        if not lock or not lock.acquire(blocking=False):
            self.view = {}
            return
        try:
            if watch['turn'] != tail.turn or host.watch_key != (tail.price_epoch, tail.price_revision, tail.turn, tail.read_warning):
                self.view = {}
                return
            key = (tail.session, host.watch_key, id(tail))
            if key != self.selection:
                self.samples = recent_samples(tail, watch)
                self.selection = key
        finally:
            lock.release()

        count = len(self.samples)
        direct = {}
        if count:
            # 仅进程内缓存。换号时清空，晚到的结果只归原会话、原模型及原样本。
            ids = tuple((turn, at, sample['expected_count'], sample['text']) for turn, at, sample in self.samples)
            job = (host.thread, scope(watch), ids)
            if not self.task and job not in self.cache:
                try:
                    self.task = Detection([row[2] for row in self.samples], target=scope(watch)[0])
                    self.job = job
                except (OSError, ValueError):
                    self._save(job, dict(status='error'))
            direct = dict(self.cache.get(job, dict(status='pending')), at=self.samples[-1][1])
        log = watch.get('title') or '等待日志'
        summary = compare(watch, latest, direct)
        self.context = (host.thread, watch['turn'])
        self.view = dict(summary=summary, log=log, count=count, direct=direct,
                         requested=watch.get('current_model'), actual=watch.get('models'),
                         effort=watch.get('current_effort'), provider=scope(watch)[2] or '线路未确认',
                         prior=latest.decision_model if latest else '',
                         prior_verdict=latest.verdict if latest else '',
                         prior_effort=latest.source.effort if latest else '',
                         prior_at=latest.finished_at if latest else None)

    def current(self, thread, watch):
        if self.enabled and self.context == (thread, watch.get('turn')):
            return self.view
        return {}

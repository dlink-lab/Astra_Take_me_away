"""把当前会话的日志、独立抽检和明确取样的回复并列核对。只触发本地计分。"""
from collections import OrderedDict
import json
import time

from astra_watch import new_question, watch_turn
from auto_probe import Probe, Turn
from dubias_local import Detection, PROBE_COUNT, RejectedSample


def scope(watch):
    return (watch.get('probe_model'), watch.get('current_effort'), watch.get('provider'))


def usable(row):
    return (row.complete and not row.failed and not row.completion_conflict and row.number_sample
            and row.start and len(row.questions) == 1 and not row.dot_tool and not row.clock.calls)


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
        if not usable(row):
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
    def __init__(self, directory, demo=False, enabled=None):
        self.demo = demo
        self.enabled = not demo and enabled is not False
        # 只读兼容上一版偏好。新选择由浮窗统一存入 ui-settings.json。
        legacy = directory/'dot-monitor.json'
        if not demo and enabled is None and legacy.exists():
            try:
                self.enabled = json.loads(legacy.read_text(encoding='utf-8'))['enabled'] is True
            except (OSError, ValueError, TypeError, KeyError):
                self.enabled = False
        self.reset()

    def configure(self, enabled):
        if not self.demo:
            self.enabled = enabled
            self.selection, self.samples, self.view = None, [], {}
            if not enabled and not self.batch:
                self.close()
                self.cache.clear()

    def reset(self):
        self.close()
        self.clear_batch()
        self.cache = OrderedDict()
        self.job = self.selection = self.context = None
        self.samples = []
        self.view = {}

    def clear_batch(self):
        self.bound = self.pending = None
        self.batch, self.batch_result = [], {}
        self.batch_notice = ''
        self.fingerprints = set()
        self.started = 0

    def can_sample(self, host, watch):
        model, effort, provider = scope(watch)
        return bool(not self.demo and host.follow and host.thread and host.thread == host.confirmed_thread
                    and not host.loading and not host.error and watch.get('turn') and model and effort
                    and provider and provider != '?' and len(self.batch) < PROBE_COUNT
                    and (self.bound is None or self.bound == (host.thread, scope(watch))))

    def arm(self, host, watch):
        if not self.can_sample(host, watch):
            return None
        if self.pending is None:
            self.bound = host.thread, scope(watch)
            self.pending = new_question()
            self.started = time.time()
            self.batch_notice = ''
        return self.pending

    def _collect(self, tail):
        # 同一批只收取出题之后的新轮次。切换对话时既不重绑，也不丢失待测题。
        for ident in reversed(tail.turns):
            row = tail.turns[ident]
            if not row.complete or row.questions.get(self.pending, 0) < self.started:
                continue
            self.pending = None
            data = watch_turn(tail, ident)
            if not usable(row) or data['state'] not in ('aligned', 'persistent'):
                self.batch_notice = '回复无效或记录不完整，请重新取样'
            elif (scope(data) != self.bound[1] or data['models'] != self.bound[1][0]
                  or len(self.fingerprints | row.fingerprints) > 1):
                self.batch_notice = '模型、档位或线路发生变化，请清空后重测'
            elif any(k == ident or sample['text'] == row.number_sample['text'] for k, _, sample in self.batch):
                self.batch_notice = '重复样本未计入，请重新取样'
            else:
                self.fingerprints.update(row.fingerprints)
                self.batch.append((ident, row.end, row.number_sample))
            return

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

    def _rank(self, thread, identity, samples):
        if not samples:
            return {}
        # 两个页面共用同一个离线计分任务和缓存，样本不写进状态摘要。
        ids = tuple((k, at, s['expected_count'], s['text']) for k, at, s in samples)
        job = (thread, identity, ids)
        if not self.task and job not in self.cache:
            try:
                self.task = Detection([r[2] for r in samples], target=identity[0])
                self.job = job
            except (OSError, ValueError):
                self._save(job, dict(status='error'))
        return dict(self.cache.get(job, dict(status='pending')), at=samples[-1][1])

    def poll(self, host, watch, latest):
        self._finish()
        tail = host.tail
        if (self.demo or not watch.get('turn') or not tail or tail.session != host.thread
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
            if self.pending and self.bound == (host.thread, scope(watch)) and key != self.selection:
                self._collect(tail)
            if self.enabled and key != self.selection:
                self.samples = recent_samples(tail, watch)
            self.selection = key
        finally:
            lock.release()

        if self.batch and self.bound == (host.thread, scope(watch)):
            self.batch_result = self._rank(host.thread, scope(watch), self.batch)
        if not self.enabled:
            self.view = {}
            return
        count = len(self.samples)
        direct = self._rank(host.thread, scope(watch), self.samples)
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

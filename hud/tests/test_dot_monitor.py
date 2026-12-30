"""用合成会话验证静默核对，无 CLI 和网络请求。"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from astra_watch import QUESTION, TARGET, watch_turn
from auto_probe import Probe, Turn
from dot_monitor import DotMonitor, recent_samples, ranked_result, compare
from hud_fixtures import obj
from telemetry import SessionTelemetry


def score(n, winner=TARGET, confidence=.97):
    return dict(used=n, ranked=[(winner, confidence), ('other', .03)], covered=True,
                target_stats={'shared':False, 'rank':1})


class DotChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.monitor = DotMonitor(self.root)
        self.addCleanup(self.monitor.close)
        self.tail = SessionTelemetry('unused', 'dot')
        self.host = SimpleNamespace(tail=self.tail, thread='dot', confirmed_thread='dot', follow=True,
                                    loading=False, error=None, read_locks={'dot':threading.Lock()})

    def turn(self, i, *, effort='high', fp='fp-one', model=TARGET, provider='openai',
             answer=None, prompt=None, tool=False, failed=False, actual=None):
        def emit(t, event='event_msg', **values):
            self.tail.consume(obj(event, dict(turn_id=str(i), **values), i*10+t))
        emit(0, type='task_started')
        emit(1, 'turn_context', model=model, effort=effort, model_provider=provider)
        emit(2, type='user_message', message=prompt or QUESTION.format(n=300))
        if tool:
            emit(3,'response_item', type='web_search_call')
        emit(4,'token_usage_record', model=actual or model, response_id=str(i), system_fingerprint=fp,
             usage={'input_tokens':5,'output_tokens':300})
        emit(5,type='turn_aborted' if failed else 'task_complete', last_agent_message=answer or (str(i)+', ')*300)
        self.host.watch_key=(self.tail.price_epoch,self.tail.price_revision,self.tail.turn,self.tail.read_warning)
        return watch_turn(self.tail, self.tail.turn)

    def test_only_explicit_complete_turns(self):
        self.turn(1,prompt='写个例子')
        self.turn(2,tool=True)
        self.turn(3,failed=True)
        self.turn(4,answer='说明：1,2,3')
        self.turn(5)
        self.turn(6,answer='5, '*300)
        w=self.turn(7,prompt='下一题')
        self.assertEqual([r[0] for r in recent_samples(self.tail,w)],['6'])
        self.assertEqual(recent_samples(self.tail,self.turn(8,actual='different')),[])
        self.assertEqual(recent_samples(self.tail,self.turn(9,provider='')),[])

    def test_same_scope_only_and_three_most_recent(self):
        for i in range(1,6):
            w=self.turn(i)
        self.assertEqual([r[0] for r in recent_samples(self.tail,w)],['3','4','5'])
        for i,changes in enumerate((dict(effort='max'),dict(provider='provider2'),dict(fp='fp-new'),
                                    dict(model='other')),6):
            self.assertEqual([r[0] for r in recent_samples(self.tail,self.turn(i,**changes))],[str(i)])

    @patch('dot_monitor.Detection')
    def test_nonblocking_local_job_switch_and_prefs(self, make):
        job=make.return_value
        job.proc.poll.return_value=None
        job.start=10**12
        job.read.return_value=score(1)
        w=self.turn(1)
        self.monitor.poll(self.host,w,None)
        args,kwargs=make.call_args
        self.assertEqual(args[0],[w['number_sample']])
        self.assertEqual(kwargs,dict(target=TARGET))
        self.assertEqual(self.monitor.view['summary'],'计分中')
        self.host.confirmed_thread='other'
        job.proc.poll.return_value=0
        self.monitor.poll(self.host,w,None)
        self.assertEqual(self.monitor.view,{})
        self.host.confirmed_thread='dot'
        self.monitor.poll(self.host,w,None)
        self.assertEqual(self.monitor.view['summary'],'样本不足')
        self.assertNotIn('confidence',self.monitor.view['direct'])
        self.assertNotIn('expected_count',json.dumps(self.monitor.view))
        self.assertNotIn('1 1 1',json.dumps(self.monitor.view))
        make.assert_called_once()
        self.monitor.configure(False)
        self.assertFalse(self.monitor.enabled)
        self.assertFalse((self.root/'dot-monitor.json').exists())
        self.monitor.poll(self.host,w,None)
        self.assertFalse(self.monitor.view)
        self.assertFalse(self.monitor.cache)
        self.monitor.configure(True)
        self.assertTrue(self.monitor.enabled)

    def test_existing_preferences_migrate_without_changing_legacy_file(self):
        path=self.root/'dot-monitor.json'
        path.write_text('{"enabled":false}',encoding='utf-8')
        self.assertFalse(DotMonitor(self.root).enabled)
        self.assertTrue(DotMonitor(self.root, enabled=True).enabled)
        self.assertEqual(path.read_text(encoding='utf-8'),'{"enabled":false}')

    @patch('dot_monitor.Detection')
    def test_native_batch_pins_target_rejects_history_and_shares_offline_job(self, make):
        w=self.turn(1)
        job=make.return_value
        job.proc.poll.return_value=0
        job.read.return_value=score(1)
        dot=self.monitor
        with patch('dot_monitor.time.time',return_value=self.tail.turns['1'].end), \
                patch('dot_monitor.new_question',return_value=QUESTION.format(n=300)):
            question=dot.arm(self.host,w)
            self.assertTrue(question)
            self.assertEqual(question,dot.arm(self.host,w))
        dot.poll(self.host,w,None)
        self.assertFalse(dot.batch)
        self.host.thread='other'
        self.assertFalse(dot.can_sample(self.host,w))
        self.host.thread='dot'
        self.assertFalse(dot.can_sample(self.host,dict(w,current_effort='medium')))
        w=self.turn(2,prompt=question)
        dot.poll(self.host,w,None)
        self.assertEqual(len(dot.batch),1)
        self.assertIsNone(dot.pending)
        dot.poll(self.host,w,None)
        self.assertEqual(dot.batch_result['winner'],TARGET)
        self.assertEqual(make.call_count,3)  # 历史一组、本批一组和自动两组串行计分
        self.assertEqual([len(call.args[0]) for call in make.call_args_list],[1,1,2])
        make.return_value.read.return_value=score(2)
        dot.poll(self.host,w,None)
        make.assert_called_with([self.tail.turns['1'].number_sample,self.tail.turns['2'].number_sample],target=TARGET)
        self.assertEqual(make.call_count,3)
        dot.clear_batch()
        self.assertIsNone(dot.bound)

    @patch('dot_monitor.Detection')
    def test_explicit_batch_works_when_auto_off(self, make):
        dot=self.monitor
        dot.configure(False)
        w=self.turn(1,prompt='ordinary')
        for i in (2,3,4):
            with patch('dot_monitor.time.time',return_value=self.tail.turns[str(i-1)].end):
                question=dot.arm(self.host,w)
            w=self.turn(i,prompt=question)
            make.return_value.proc.poll.return_value=0
            make.return_value.read.return_value=score(i-1)
            dot.poll(self.host,w,None)
            dot.poll(self.host,w,None)
        self.assertEqual(len(dot.batch),3)
        self.assertFalse(dot.can_sample(self.host,w))
        self.assertEqual(dot.batch_result['status'],'match')
        self.assertEqual(dot.view,{})
        self.assertEqual(make.call_count,3)
        self.assertTrue(all(call.args[0] for call in make.call_args_list))
        dot.reset()
        self.assertFalse(dot.batch)
        self.assertIsNone(dot.bound)

    def test_verdict_requires_three_independent_sources(self):
        watch=self.turn(1)
        probe=Probe(Turn('dot','1',0,True,'high'), '新对话', target=TARGET,
                    used=3, winner=TARGET,confidence=.99)
        direct=ranked_result(score(3),3,TARGET)
        self.assertEqual(compare(watch,probe,direct),'三项相符')
        self.assertEqual(compare(watch,None,direct),'待独立抽检')
        self.assertEqual(compare(watch,probe,{}),'待直接取样')
        probe.source.effort='medium'
        self.assertEqual(compare(watch,probe,direct),'同型号 · 不同档')
        self.assertEqual(compare(watch,probe,ranked_result(score(3,'other'),3,TARGET)),'取样有差异')
        self.assertEqual(compare(watch,probe,ranked_result(score(2),3,TARGET)),'取样待核对')
        shared=score(3)
        shared['target_stats']['shared']=True
        self.assertEqual(compare(watch,probe,ranked_result(shared,3,TARGET)),'取样待核对')
        self.assertEqual(compare(dict(watch,state='conflict'),probe,direct),'日志有变化')

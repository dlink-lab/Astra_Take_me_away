"""同名、切窗和迟到的本地记录。所有消息均为合成样本。"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from backports import zstd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from message_match import MessageMatch
from routing import VISIBLE_MESSAGE, resolve_thread
from runtime import RuntimeEngine


A = '00000001-0000-7000-8000-000000000001'
B = '00000002-0000-7000-8000-000000000002'
TITLE = '同名对话'
SHARED = '请按照我们昨天讨论的思路继续上一次的工作'
ONE = '请列出湖面风速和水深的观测记录'
TWO = '请给出冰水交界面区域的独立复算结果'


def record(kind, **values):
    return (json.dumps(dict(type=kind, payload=values), ensure_ascii=False)+'\n').encode()


def user(text):
    return record('event_msg', type='item_completed',
                  item=dict(type='UserMessage', content=[dict(type='text', text=text)]))


class MessageMatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.folder = self.home/'sessions'
        self.folder.mkdir()
        self.files = {k: self.folder/('rollout-'+k+'.jsonl') for k in (A,B)}
        self.sessions = []
        for ident,text in ((A,ONE),(B,TWO)):
            self.files[ident].write_bytes(record('session_meta',id=ident)+user(SHARED)+user(text))
            self.sessions.append(dict(id=ident, name=TITLE, files=[str(self.files[ident])]))
        self.matcher = MessageMatch(self.home)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.pool.shutdown)

    def resolve(self, text, **extra):
        frame = dict(document_title=TITLE, text=text, **extra)
        def match(rows, lines):
            return self.matcher.match(rows,lines,self.pool)
        resolve_thread(frame,self.sessions,{},evidence=match)
        if self.matcher.pending:
            self.matcher.pending.result(timeout=4)
        return resolve_thread(frame,self.sessions,{},evidence=match)

    def test_visible_content_reused_window_does_not_cross_threads(self):
        self.assertEqual(self.resolve(ONE), (A,VISIBLE_MESSAGE))
        self.assertEqual(self.resolve(TWO, mapped_thread=A), (B,VISIBLE_MESSAGE))
        self.assertIsNone(self.resolve(SHARED)[0])
        self.assertIsNone(self.resolve(ONE+'\n'+TWO, mapped_thread=A)[0])
        self.assertIsNone(self.resolve('好的\n继续\n123456789012345')[0])
        self.assertNotIn(ONE,repr(self.matcher.cache))

    def test_only_distinct_lines_outside_titles_and_headers(self):
        self.sessions.append(dict(id='unrelated',name=TWO))
        self.assertIsNone(self.resolve(TWO)[0])
        self.assertEqual(self.resolve(ONE)[0],A)

    def test_user_and_assistant_without_tools(self):
        reply = '上游表面张力采用第二组参数'
        other = '总体积计算请对照三个网格分别积分'
        with self.files[A].open('ab') as f:
            f.write(record('event_msg',type='task_complete',last_agent_message='**'+reply+'**\n'+other))
            f.write(record('response_item',type='function_call_output',output=TWO))
        self.assertIsNone(self.resolve(reply)[0])
        self.assertEqual(self.resolve(reply+'\n'+other)[0],A)
        self.assertEqual(self.resolve(TWO)[0],B)

    def test_partial_utf8_then_append_and_compressed_mirror(self):
        path=self.files[B]
        path.with_suffix('.jsonl.zst').write_bytes(zstd.compress(path.read_bytes()))
        path.unlink()
        self.assertEqual(self.resolve(TWO)[0],B)
        later='今天下游观测点的温度变化如何解释'
        data=user(later)
        with self.files[A].open('ab') as f:
            f.write(data[:-9])
        self.matcher.refresh=0
        self.assertIsNone(self.resolve(later)[0])
        with self.files[A].open('ab') as f:
            f.write(data[-9:])
        self.matcher.refresh=0
        self.assertEqual(self.resolve(later)[0],A)

    def test_missing_wrong_owner_and_bad_data_block_guess(self):
        for bad in (b'',record('session_meta',id=A),b'invalid\n',b'{"type":"session_meta"}\n'):
            self.files[B].write_bytes(bad)
            self.matcher=MessageMatch(self.home)
            self.assertIsNone(self.resolve(ONE)[0])
        self.files[B].unlink()
        self.matcher=MessageMatch(self.home)
        self.assertIsNone(self.resolve(ONE)[0])

    def test_single_title_and_durable_skip_disk(self):
        match=Mock(side_effect=AssertionError('unexpected background work'))
        frame=dict(document_title=TITLE,text=TWO)
        self.assertEqual(resolve_thread(frame,self.sessions[:1],{},evidence=match)[0],A)
        self.assertIsNone(resolve_thread(frame,self.sessions,dict(connected=True,durable_ids=[B]),evidence=match)[0])

    def test_live_route_waits_for_two_frames_and_drops_old_view(self):
        w=RuntimeEngine()
        w._init_runtime_state(home=self.home,data=self.home/'data')
        self.addCleanup(w.log_pool.shutdown)
        w.sessions=self.sessions
        w.bind=Mock()
        frame=dict(hwnd=42,header_keys=['key'],headers=[TITLE],document_title=TITLE,text=ONE)
        w._route_frame(frame)
        w.message_match.pending.result(timeout=4)
        self.assertEqual(w.ambiguous_ids,{A,B})
        w._route_frame(frame)
        w.bind.assert_not_called()
        frame['text']=TWO
        w._route_frame(frame)
        w.bind.assert_not_called()
        w.proposed_at-=1
        w._route_frame(frame)
        w.bind.assert_called_once_with(B)
        self.assertFalse(w.views)
        frame['text']=SHARED
        w._route_frame(frame)
        self.assertTrue(w.loading)
        self.assertIsNone(w.confirmed_thread)
        self.assertEqual(w.ambiguous_ids,{A,B})

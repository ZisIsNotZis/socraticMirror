import json
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from browser_host import ROOT, Session, server, EDIT


class BrowserTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'test'
        self.raw = json.loads((ROOT/'research/host_v4/live-raw.json').read_text(encoding='utf8'))
        self.requests = []
        def replay(messages):
            self.requests.append(messages)
            return self.raw[len(self.requests)-1]['text']
        self.s = Session(self.folder, replay)

    def run_action(self, action, **params):
        return self.s.run(dict(action=action, version=self.s.version, consent=True, **params))

    def replay(self):
        for line in ['我想看看自己对大模型评测的理解，可以从一个具体的例子开始吗？',
                     '我会先查这些题是不是在训练数据里出现过。如果它以前见过，分数高可能只是记住了，不能说明换一批题还行。',
                     '我想先停一下。你能简单说说我刚才用到了什么依据吗？别再问了。']:
            self.run_action('chat', text=line)
        return self.run_action('draft')['draft']

    def test_edit_reason(self):
        turn,summary=self.replay()['events']
        key=turn['id']
        for reasons in ({key:'  '},{key:1},{summary['id']:'冒用'},[]):
            with self.assertRaises(ValueError):
                self.run_action('save',selected=[key],reasons=reasons,confirm=True)
        revised={key:'仅提出了检查计划'}
        with self.assertRaises(ValueError):
            self.run_action('save',selected=[key,summary['id']],reasons=revised,confirm=True,edits=summary)
        self.assertEqual(self.s.review()['events'][0],turn)
        self.run_action('save',selected=[key],reasons=revised,confirm=True)
        page=(self.folder/'map.html').read_text()
        self.assertIn(revised[key],page)
        self.assertIn(turn['claims'][0]['quote'],page)
        self.assertNotIn(summary['model'],page)

    def test_approval(self):
        draft = self.replay()
        self.assertEqual(draft['messages'], self.requests[-1])
        self.assertEqual(self.requests[2], [self.s.system,*self.s.history[:-1]])
        turn, summary = draft['events']
        for ids in ([], ['forged'], [summary['id']]):
            with self.assertRaises(ValueError):
                self.run_action('save', selected=ids, confirm=True, edits=summary)
        self.assertFalse(self.folder.exists())
        edits = {k:summary[k] for k in EDIT}
        edits.update(model='本人更正', refs=[], quote='伪造')
        self.run_action('save', selected=[turn['id'],summary['id']], confirm=True, edits=edits)
        page = (self.folder/'map.html').read_text(encoding='utf8')
        self.assertIn('本人更正',page)
        self.assertNotIn('伪造',page)
        self.run_action('clear')
        self.s.call = lambda m:self.requests.append(m) or '继续'
        self.run_action('chat', text='下一次')
        self.assertNotIn('本人更正',str(self.requests[-1]))
        self.assertEqual(len(self.requests[-1]),2)

    def test_invalid(self):
        self.raw[-1]['text']='{"entries":[{"turn":2}]}'
        draft=self.replay()
        self.assertTrue(draft['invalid'])
        self.assertEqual(draft['reply'],self.raw[-1]['text'])
        self.assertFalse(self.folder.exists())

    def test_consent_and_undo(self):
        with self.assertRaises(ValueError):
            self.s.run(dict(action='chat',version=0,text='test'))
        self.assertFalse(self.requests)
        self.replay()
        self.run_action('undo')
        self.assertIsNone(self.s.draft)
        self.assertTrue(self.s.run(dict(action='undo',version=4))['error'])
        self.assertEqual(len(self.s.history),4)

    def test_wait_does_not_duplicate_or_hide_failures(self):
        from unittest.mock import patch
        entered=threading.Event()
        release=threading.Event()
        def slow(messages):
            self.requests.append(messages)
            entered.set()
            release.wait(5)
            raise ValueError()
        self.s.call=slow
        with patch('browser_host.time.monotonic',return_value=15) as now:
            worker=threading.Thread(target=self.run_action,args=('chat',),kwargs={'text':'匿名测试'})
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                now.return_value=350
                self.assertEqual(self.run_action('state')['elapsed'],335)
                self.assertTrue(self.run_action('chat',text='第二次')['busy'])
                self.assertEqual(len(self.requests),1)
            finally:
                release.set()
                worker.join()
        self.assertTrue(self.run_action('state')['error'])
        self.assertFalse(self.run_action('clear')['error'])

    def test_clear_cancels_real_retry_loop(self):
        from unittest.mock import patch
        from calibration.mirror import client
        self.s=Session(self.folder)
        waiting=threading.Event()
        def backoff(*args):
            waiting.set()
            return 7200
        with patch.object(client,'ENDPOINTS',('offline.invalid',)), patch.dict(client.os.environ,MIRROR_API_KEY='offline'), \
             patch.object(client.urllib.request,'build_opener') as build, \
             patch.object(client.random,'uniform',side_effect=backoff):
            send=build.return_value.open
            send.side_effect=ConnectionRefusedError()
            worker=threading.Thread(target=self.run_action,args=('chat',),kwargs={'text':'已清空的内容'},daemon=True)
            worker.start()
            try:
                self.assertTrue(waiting.wait(2))
                self.assertFalse(self.run_action('clear')['busy'])
                worker.join(2)
                self.assertFalse(worker.is_alive())
                send.assert_called_once()
                self.assertFalse(self.s.history or self.s.traces or self.s.last_error)
            finally:
                if self.s.cancel:self.s.cancel.set()
                worker.join(2)

    def test_clear_does_not_unlock_new_request(self):
        entered=[threading.Event(),threading.Event()]
        release=[threading.Event(),threading.Event()]
        def slow(messages):
            i=int(messages[-1]['content'])
            entered[i].set()
            release[i].wait(5)
            return str(i)
        self.s.call=slow
        workers=[threading.Thread(target=self.run_action,args=('chat',),kwargs={'text':str(i)}) for i in range(2)]
        try:
            workers[0].start()
            self.assertTrue(entered[0].wait(2))
            old=self.s.cancel
            self.assertFalse(self.run_action('clear')['busy'])
            self.assertTrue(old.is_set())
            workers[1].start()
            self.assertTrue(entered[1].wait(2))
            release[0].set()
            workers[0].join(2)
            self.assertTrue(self.s.busy)
            self.assertEqual(self.s.history,[])
        finally:
            for gate in release:gate.set()
            for w in workers:
                if w.ident is not None:w.join()
        self.assertEqual([m['content'] for m in self.s.history],['1','1'])

    def test_clear_pending(self):
        self.s.call=lambda m:self.run_action('clear') and '晚到'
        self.run_action('chat',text='你好')
        self.assertFalse(self.s.history)
        self.assertFalse(self.s.busy)

    def test_http(self):
        with server(self.s) as app:
            thread=threading.Thread(target=app.serve_forever, args=(.02,))
            thread.start()
            try:
                headers={'Content-Type':'application/json','Origin':'http://'+app.host,'X-Session':app.token}
                def post(action,extra):
                    with_connection=HTTPConnection(app.host,timeout=3)
                    try:
                        with_connection.request('POST','/api',json.dumps(dict(action=action,version=self.s.version)),{**headers,**extra})
                        return with_connection.getresponse().status
                    finally:
                        with_connection.close()
                for key in ['Origin','Host','X-Session']:
                    self.assertEqual(post('state',{key:'bad'}),403)
                self.assertEqual(post('state',{}),200)
                self.assertEqual(post('download',{}),400)
                turn=self.replay()['events'][0]
                self.run_action('save',selected=[turn['id']],confirm=True)
                self.assertEqual(post('download',{}),200)
            finally:
                app.shutdown()
                thread.join()

    def test_local_hint_does_not_raise_prediction(self):
        from engine import atlas,prospect
        self.run_action('chat',text='请提示')
        self.run_action('chat',text='应该看首字等待。')
        params=dict(turn=3,quote='首字等待',node='latency',kind='hint',why='听过提示',confirm=True)
        for bad in (dict(turn=2),dict(quote='杜撰'),dict(turn=True),dict(node='?'),
                    dict(kind='transfer'),dict(confirm=False),dict(why='')):
            with self.assertRaises(ValueError):
                self.run_action('note',**{**params,**bad})
        self.assertFalse(self.folder.exists())
        result=self.run_action('note',**params)
        self.assertFalse(result['saved'])
        self.assertFalse(self.folder.exists())
        selected=[result['draft']['events'][0]['id']]
        self.assertTrue(self.run_action('save',selected=selected,confirm=True)['saved'])
        self.assertEqual(len(self.requests),2)
        model=atlas.update(self.folder,[])
        entry=next(n for n in model['nodes'] if n['id']=='latency')
        self.assertEqual(entry['status'],'touched')
        self.assertEqual(entry['evidence'][0]['prompt'],self.raw[0]['text'])
        prospect.prepare(self.folder)
        events=prospect.ledger(self.folder)
        self.assertEqual(events[prospect.key('f',0)]['question_adjusted'],
                         events[prospect.key('b',0)]['question_prior'])

    def add_note(self,turn):
        return self.run_action('note',turn=turn,quote=self.s.history[turn-1]['content'],
                               node='latency',kind='hint',why='仅听过提示',confirm=True)['draft']

    def test_overridden_turn_cannot_support_summary(self):
        original=self.replay()
        turn,insight=original['events']
        revised=self.add_note(3)
        self.assertTrue(revised['summary_removed'])
        self.assertEqual(len(revised['events']),1)
        replacement=revised['events'][0]
        self.assertTrue(replacement['manual'])
        for ids in ([turn['id']],[replacement['id'],insight['id']]):
            with self.assertRaises(ValueError):
                self.run_action('save',selected=ids,confirm=True,edits=insight)
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.run_action('unselect',turn=3)['draft'],original)

    def test_mixed_evidence_one_scene(self):
        self.replay()
        self.add_note(1)
        events=self.add_note(5)['events']
        self.assertEqual([x['id'].split('-')[-1] for x in events],['1','3','5','summary'])
        self.run_action('save',selected=[x['id'] for x in events],confirm=True,edits=events[-1])
        from engine import atlas
        model=atlas.update(self.folder,[])
        self.assertEqual(model['turns'],3)
        self.assertEqual(len(model['insights']),1)
        entries=[e for n in model['nodes'] for e in n['evidence']]
        self.assertEqual(len({e['scene'] for e in entries}),1)
        self.assertEqual(sum(e.get('source')=='本人选录' for e in entries),2)

    def test_saved_map_keeps_independent_reasons_from_one_sentence(self):
        from engine import atlas, dialogue
        sentence='我核对原文，因为数字可能对，年份却不对。'
        history=[dict(role='user',content=sentence)]
        draft=dict(entries=[dict(turn=1,node='citation_grounding',kind='derive',move='检验',
                                 stage='reasoning',evidence=sentence,
                                 more=[dict(move='边界',evidence='数字可能对'),
                                       dict(move='解释',evidence='年份却不对')])],insight=None)
        events=dialogue.compile_draft(history,json.dumps(draft,ensure_ascii=False),'synthetic','synthetic',practice=False)
        self.s.draft=dict(events=events)
        self.run_action('save',selected=[events[0]['id']],confirm=True)
        model=atlas.update(self.folder,[])
        evidence=next(n for n in model['nodes'] if n['id']=='citation_grounding')['evidence'][0]
        self.assertEqual([b['span'] for b in evidence['branches']],
                         [sentence,'数字可能对','年份却不对'])
        page=(self.folder/'map.html').read_text(encoding='utf8')
        self.assertIn('独立理由分别保留',page)
        self.assertIn('数字可能对',page)
        self.assertIn('年份却不对',page)

    def test_correction_drops_stale_branches_and_blocks_dependent_insight(self):
        from engine import atlas, dialogue
        sentence='我核对原文，因为数字可能对，年份却不对。'
        history=[dict(role='user',content=sentence)]
        draft=dict(entries=[dict(turn=1,node='citation_grounding',kind='derive',move='检验',
                                 stage='reasoning',evidence=sentence,
                                 more=[dict(move='边界',evidence='数字可能对'),
                                       dict(move='解释',evidence='年份却不对')])],insight=None)
        events=dialogue.compile_draft(history,json.dumps(draft,ensure_ascii=False),'correct','synthetic',practice=True)
        self.s.draft=dict(events=events)
        reasons={events[0]['id']:'纠正后的单一理由'}
        with self.assertRaises(ValueError):
            self.run_action('save',selected=[event['id'] for event in events],reasons=reasons,confirm=True)
        self.run_action('save',selected=[events[0]['id']],reasons=reasons,confirm=True)
        model=atlas.update(self.folder,[])
        evidence=next(n for n in model['nodes'] if n['id']=='citation_grounding')['evidence'][0]
        self.assertEqual(evidence['why'],'纠正后的单一理由')
        self.assertNotIn('branches',evidence)
        self.assertFalse(model['insights'])

    def test_notes_stay_local(self):
        self.run_action('chat',text='想聊聊')
        self.add_note(1)
        self.run_action('chat',text='继续')
        self.assertNotIn('仅听过提示',str(self.requests))
        self.add_note(3)
        self.assertEqual(len(self.run_action('undo')['draft']['events']),1)
        self.assertIsNone(self.run_action('clear')['draft'])

    def test_format_retry_opt_in(self):
        self.raw[-1]['text']='{"entries":[{"why":"不能直接说"验证过""}]}'
        original=self.replay()
        self.assertTrue(original['syntax_error'])
        with self.assertRaises(ValueError):
            self.s.run(dict(action='retry',version=self.s.version))
        self.assertEqual(len(self.requests),4)
        from unittest.mock import Mock
        self.s.call=Mock(return_value='{"entries":[],"insight":null}')
        retry=self.run_action('retry')['draft']
        self.assertEqual(retry['previous'],original['reply'])
        self.assertNotIn('response_format',retry)
        self.s.call.assert_called_once_with(original['messages'])
        self.assertFalse(retry['events'])
        with self.assertRaises(ValueError):
            self.run_action('retry')
        self.assertFalse(self.folder.exists())

    def test_format_retry_not_for_bad_evidence(self):
        self.raw[-1]['text']='{"entries":[{"turn":2}]}'
        self.assertTrue(self.replay()['invalid'])
        with self.assertRaises(ValueError):
            self.run_action('retry')
        self.assertFalse(self.folder.exists())

    def test_format_retry_still_validates(self):
        self.raw[-1]['text']='{'
        original=self.replay()
        self.s.call=lambda messages:'{"entries":[{"turn":2}]}'
        retry=self.run_action('retry')['draft']
        self.assertTrue(retry['invalid'])
        self.assertEqual(retry['previous'],original['reply'])
        self.assertFalse(retry['events'])
        self.assertFalse(self.folder.exists())

    def test_exact_request_bytes_and_erasure(self):
        import hashlib
        from unittest.mock import patch
        session=Session(self.folder)
        sent=[]
        replies=iter(['回答一','回答二','{','{"entries":[]}'])
        def send(payload,key,*,cancel=None):
            sent.append(payload)
            return dict(choices=[dict(finish_reason='stop',message=dict(content=next(replies)))])
        def run(action,**kw):
            return session.run(dict(action=action,version=session.version,consent=True,**kw))
        def trace(index):
            return session.request_body(dict(version=session.version,index=index))
        with patch('explore.complete',send):
            run('chat',text='  原文“引号”\n下一行  ')
            run('chat',text='另一句')
            run('draft')
            run('retry')
        self.assertEqual(len(sent),4)
        for index,payload in zip([0,1,'previous','draft'],sent):
            self.assertEqual(json.loads(payload)['model'],'default')
            record=trace(index)
            self.assertEqual(record['body'].encode(),payload)
            self.assertEqual(record['sha256'],hashlib.sha256(payload).hexdigest())
            self.assertNotIn('Authorization',record['body'])
        old=session.version
        run('undo')
        with self.assertRaises(ValueError):
            session.request_body(dict(version=old,index=0))
        for index in [1,'draft','previous',False,-1]:
            with self.assertRaises(ValueError):
                trace(index)
        self.assertEqual(trace(0)['body'].encode(),sent[0])
        run('clear')
        with self.assertRaises(ValueError):
            trace(0)
        self.assertFalse(self.folder.exists())

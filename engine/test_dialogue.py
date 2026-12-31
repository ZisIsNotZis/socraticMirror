"""Run against a test profile, without a real model or personal data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch
from engine import dialogue as candidate
import browser_host as host
import explore
from engine import atlas


class Paths(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)/'demo'
        self.user='我还要看看原文里的年份，因为数字可能对，年份却不对。'
        self.initial=json.dumps(dict(request='反馈',basis='未展示',limit='只限假设',reply='你在核对年份。'),ensure_ascii=False)
        self.draft=json.dumps(dict(entries=[dict(turn=1,kind='derive',move='检验',stage='plan',
            node='citation_grounding',evidence='主持原话',why='不能进入地图',
            practice=dict(question='引用时间匹配吗？',field='原文的年份',action='不可信操作'))]),ensure_ascii=False)

    def test_browser_request_and_map(self):
        session=host.Session(self.folder,protocol=candidate)
        replies=iter([self.initial,'普通正文',self.draft])
        def send(payload,key,*,cancel):
            return dict(choices=[dict(finish_reason='stop',message=dict(content=next(replies)))])
        def act(action,**kwargs):
            return session.run(dict(action=action,version=session.version,consent=True,**kwargs))
        def inspect(index):
            return session.request_body(dict(version=session.version,index=index))
        with patch('explore.complete',send):
            self.assertEqual(act('chat',text=self.user)['history'][-1]['content'],'你在核对年份。')
            self.assertEqual(inspect(0)['reply'],self.initial)
            act('chat',text='好')
            record=inspect(1)
            self.assertNotIn('未展示',record['body'])
            self.assertIn('你在核对年份。',record['body'])
            events=act('draft',practice=True)['draft']['events']
        self.assertNotIn('未展示',inspect('draft')['body'])
        self.assertEqual(len(events),2)
        self.assertIn('通过检查',events[-1]['next'])
        self.assertNotIn('不可信操作',str(events))
        self.assertIn(self.user,events[0]['claims'][0]['why'])
        self.assertNotIn('不能进入地图',str(events))
        self.assertEqual(events[0]['claims'][0]['stage'],'plan')
        act('save',selected=[v['id'] for v in events],confirm=True,edits=events[-1])
        self.assertEqual(atlas.update(self.folder,[])['turns'],1)
        act('clear')
        self.assertFalse(session.traces or session.originals or session.history)
        with self.assertRaises(ValueError):inspect(0)

    def test_quote_requires_user_request(self):
        h=[dict(role='user',content=self.user)]
        obj=dict(request='摘录',basis=self.user,reply='理由有价值',quote_request='摘一句')
        self.assertEqual(candidate.publish(json.dumps(obj),h),'理由有价值')
        h.extend([dict(role='assistant',content='回复'),dict(role='user',content='请摘一句')])
        self.assertIn(self.user,candidate.publish(json.dumps(obj),h))
        obj['basis']='回复'
        self.assertEqual(candidate.publish(json.dumps(obj),h),'理由有价值')

    def test_unescaped_prose_in_last_field(self):
        prefix='{"request":"反馈","basis":"","limit":"","reply":"'
        body='不能把"可以"说成"一定"。'
        self.assertEqual(candidate.publish(prefix+body+'"}'),body)
        for malformed in ('不成对"。','一","extra":"二"坏"', '一"}{"reply":"二'):
            with self.assertRaises(ValueError):
                candidate.publish(prefix+malformed+'"}')

    def test_local_practice_choice(self):
        history=[dict(role='user',content=self.user)]
        def draft(text,choice):
            return candidate.review_draft(history,text,'x','s',choice)
        self.assertEqual(len(draft(self.draft,False)),1)
        data=json.loads(self.draft)
        item=data['entries'][0]
        del item['practice']
        self.assertEqual(len(draft(json.dumps(data),True)),2)
        item['stage']='guess'
        self.assertEqual(len(draft(json.dumps(data),True)),1)

    def test_browser_failed_trace_and_erasure(self):
        session=host.Session(self.folder,protocol=candidate)
        replies=iter([('stop','{"reply":'),('length','半句话'),('stop',self.initial)])
        payloads=[]
        def send(payload,key,*,cancel):
            payloads.append(payload)
            finish,body=next(replies)
            return dict(choices=[dict(finish_reason=finish,message=dict(content=body))])
        def act(action,text=''):
            return session.run(dict(action=action,version=session.version,consent=True,text=text))
        def trace():
            return session.request_body(dict(version=session.version,index='failed'))
        with patch('explore.complete',send):
            for i,(tag,body) in enumerate([('stop','{"reply":'),('length','半句话')]):
                state=act('chat','失败发言'+str(i))
                self.assertEqual(state['history'],[])
                self.assertTrue(state['failed_request'])
                record=trace()
                self.assertEqual(record['body'].encode(),payloads[-1])
                self.assertEqual((record['reply'],record['finish']),(body,tag))
                self.assertEqual(len(payloads),i+1)
                if i==0:
                    act('clear')
                    with self.assertRaises(ValueError):trace()
            self.assertFalse(act('chat',self.user)['failed_request'])
            self.assertNotIn('失败发言',payloads[-1].decode())
            with self.assertRaises(ValueError):trace()

    def test_failed_terminal_record_is_not_a_turn(self):
        show=[]
        answers=Mock(side_effect=['同意','未完成','/failed','/quote','/clear','/failed','/stop'])
        call=Mock(side_effect=explore.IncompleteReply('半句','length'))
        explore.chat(self.folder,answers,show.append,call,protocol=candidate)
        failed=next(json.loads(row) for row in show if row.startswith('{'))
        self.assertEqual(failed['reply'],'半句')
        self.assertEqual(failed['messages'],call.call_args.args[0])
        self.assertIn('当前还没有发言。',show)
        self.assertIn('没有保留的失败请求。',show)
        call.assert_called_once()

    def test_practice_follows_latest_supported_reason_even_if_unordered(self):
        h=[dict(role='user',content=self.user),dict(role='assistant',content='明白。'),
           dict(role='user',content='原文和回答的对象未必相同。')]
        entry=json.loads(self.draft)['entries'][0]
        later=dict(entry,turn=3,move='边界',stage='reasoning',evidence=h[2]['content'])
        for rows in ([entry,later],[later,entry]):
            result=candidate.review_draft(h,json.dumps(dict(entries=rows)),'x','s',True)
            self.assertEqual(result[-1]['refs'],['x-3'])
            self.assertIn(h[2]['content'],result[-1]['model'])
            self.assertIn('还缺的证据',result[-1]['next'])
        later['stage']='guess'
        result=candidate.review_draft(h,json.dumps(dict(entries=[entry,later])),'x','s',True)
        self.assertEqual(result[-1]['refs'],['x-1'])

    def test_relabel_before_save_invalidates_exercise(self):
        session=host.Session(self.folder,protocol=candidate)
        h=[dict(role='user',content=self.user)]
        rows=candidate.review_draft(h,self.draft,'x','s',True)
        session.draft=dict(events=rows)
        label=dict(kind='derive',stage='plan',node='unknown_node')
        data=dict(selected=['x-1'],confirm=True,labels={'x-1':label})
        with self.assertRaises(ValueError):session.save(data)
        label['node']='data_preprocessing'
        with self.assertRaises(ValueError):
            session.save(dict(data,selected=[r['id'] for r in rows],edits=rows[-1]))
        session.save(data)
        model=atlas.update(self.folder,[])
        self.assertEqual([n['id'] for n in model['nodes'] if n['evidence']],['data_preprocessing'])
        self.assertEqual(model['insights'],[])

    def test_multiple_reasons_stay_grounded_and_do_not_count_twice(self):
        h=[dict(role='user',content=self.user)]
        data=json.loads(self.draft)
        row=data['entries'][0]
        row.update(node='引文不存在',evidence='我还要看看原文里的年份',
                   more=[dict(move='边界',evidence='数字可能对，年份却不对'),dict(move='解释',evidence='主持臆测')])
        with self.assertRaises(ValueError):candidate.compile_draft(h,json.dumps(data),'x','s')
        row['node']='离线评估'
        events=candidate.compile_draft(h,json.dumps(data),'x','s')
        self.assertEqual(len(events),1)
        claim=events[0]['claims'][0]
        self.assertEqual(claim['node'],'offline_evaluation')
        self.assertEqual(len(claim['branches']),2)
        self.assertNotIn('主持臆测',str(events))
        self.assertIn('年份却不对',claim['why'])

    def test_distinct_reason_spans_survive_when_primary_quote_contains_them(self):
        h=[dict(role='user',content=self.user)]
        data=json.loads(self.draft)
        data['entries'][0].update(evidence=self.user,more=[
            dict(move='边界',evidence='数字可能对'),
            dict(move='解释',evidence='年份却不对')])
        events=candidate.compile_draft(h,json.dumps(data),'x','synthetic',practice=False)
        branches=events[0]['claims'][0]['branches']
        self.assertEqual([item['span'] for item in branches],
                         [self.user,'数字可能对','年份却不对'])

    def test_terminal(self):
        answers=Mock(side_effect=['同意',self.user,'好','/context 4','/raw 2','/undo','/raw','/clear','/raw','/stop'])
        show=[]
        call=Mock(side_effect=[self.initial,'第二轮'])
        explore.chat(self.folder,answers,show.append,call,protocol=candidate)
        self.assertEqual(show.count(self.initial),2)
        payload=call.call_args_list[-1].args[0]
        self.assertIn(json.dumps(payload,ensure_ascii=False,indent=2),show)
        self.assertNotIn('未展示',str(payload))
        self.assertIn('还没有主持回复。',show)

    def test_damaged_packet_and_quote_role(self):
        history=[dict(role='user',content=self.user),dict(role='assistant',content='主持假设')]
        bad=json.dumps(dict(request='摘录',basis='主持假设',reply='回退'))
        self.assertEqual(candidate.publish(bad,history),'回退')
        for raw in ('{"request":"失败"','{"basis":"失败"}',''):
            with self.assertRaises(ValueError):candidate.publish(raw,history)
        events=json.loads(self.draft)
        events['entries'][0]['turn']=2
        with self.assertRaises(ValueError):candidate.compile_draft(history,json.dumps(events),'test','匿名')


if __name__=='__main__':unittest.main()

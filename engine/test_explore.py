import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
import explore
from engine import atlas, mapping, forecast


class Explore(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder=Path(folder.name)/'atlas'
        self.msg='我会先查原文。'
        self.entry=dict(turn=1,node='citation_grounding',kind='derive',quote=self.msg,why='要回到原文')
        self.insight=dict(turns=[1],model='先复核',boundary='来源未知',focus='retrieval_evaluation',
                          reason='区分两种可能',next='核对原文',test='能否找到依据')
        self.draft=json.dumps(dict(entries=[self.entry],insight=self.insight),ensure_ascii=False)

    def play(self,inputs,replies):
        call=Mock(side_effect=replies)
        explore.chat(self.folder,Mock(side_effect=inputs),lambda text:None,call)
        return call

    def test_consent_and_cancel(self):
        self.play(['否'],[]).assert_not_called()
        self.play(['同意',self.msg,'/map','保留','保留','','/stop'],['好',self.draft])
        self.assertFalse(self.folder.exists())

    def test_note_is_local(self):
        call=self.play(["同意",self.msg,"/note","1","","citation_grounding","citation_grounding","3","提出核对计划，未执行","保留","保存"],["好"])
        call.assert_called_once()
        m=atlas.update(self.folder,[])
        self.assertEqual(m["turns"],1)
        self.assertFalse(m["insights"])

    def test_note_cannot_select_host(self):
        call=self.play(["同意",self.msg,"/note","2","/note","1","杜撰","/stop"],["好"])
        call.assert_called_once()
        self.assertFalse(self.folder.exists())

    def test_quote_and_exact_past_input(self):
        inputs=['同意','甲','乙','/quote 1','/quote 2','/context 2','/context 4','/context 3',
                '/undo','/quote 3','/clear','/quote 1','/stop']
        endpoint=Mock(side_effect=['原话  甲\n下一行','回答乙'])
        shown=[]
        explore.chat(self.folder,Mock(side_effect=inputs),shown.append,endpoint)
        self.assertEqual(endpoint.call_count,2)
        self.assertEqual(shown[3:5],['甲','原话  甲\n下一行'])
        self.assertEqual(json.loads(shown[5]),endpoint.call_args_list[0].args[0])
        self.assertEqual(json.loads(shown[6]),endpoint.call_args_list[1].args[0])
        self.assertIn('请选择主持',shown[7])
        self.assertEqual(shown.count('当前对话没有这个编号。'),2)
        self.assertFalse(self.folder.exists())

    def test_invalid_local_command_does_not_leave_device(self):
        call=self.play(['同意','/quote -1','/quote 0','/quote 1 2','/context 3','/quote','/stop'],[])
        call.assert_not_called()

    def test_source_keeps_roles_order_and_spacing_local(self):
        inputs=['同意','我看发音','我补充  标注','/source 补充  标注','/undo',
                '/source 补充  标注','/clear','/source 发音','/stop']
        shown=[]
        endpoint=Mock(side_effect=['补充  标注','再补充  标注'])
        explore.chat(self.folder,Mock(side_effect=inputs),shown.append,endpoint)
        self.assertEqual(endpoint.call_count,2)
        self.assertEqual(shown[4:7],['2　主持　补充  标注','3　你　我补充  标注','4　主持　再补充  标注'])
        self.assertIn('1 条发言',shown[8])
        self.assertIn('0 条发言',shown[-1])
        self.assertFalse(self.folder.exists())

    def test_undo(self):
        for command in ('/undo','/clear'):
            call=self.play(['同意','撤掉这句',command,self.msg,'/map','','/stop'],['旧回复','好',self.draft])
            for args in call.call_args_list[1:]:
                self.assertNotIn('撤掉这句',str(args))
                self.assertNotIn('旧回复',str(args))
            self.assertFalse(self.folder.exists())

    def test_injection(self):
        for change in [dict(turn=2),dict(turn=True),dict(quote='虚构'),dict(kind='transfer'),dict(node='fake')]:
            h=[dict(role='user',content=self.msg),dict(role='assistant',content=self.msg)]
            with self.assertRaises(ValueError):
                mapping.compile_draft(h,json.dumps(dict(entries=[dict(self.entry,**change)])),'id','s')

    def test_save_correct_withdraw(self):
        self.play(['同意',self.msg,'/map','保留','修改','','','','试着找反例','','保留','保存'],['好',self.draft])
        model=atlas.update(self.folder,[])
        self.assertEqual(model['insights'][0]['next'],'试着找反例')
        target=model['insights'][0]['refs'][0]
        forecast.update(self.folder,dict(type='baseline',id='b',prompt='新题',observable='查证',source='fixed',without_map=.5))
        forecast.update(self.folder,dict(type='forecast',id='f',target='b',refs=[target],reason='查证',with_map=.65))
        explore.correct(self.folder,target,Mock(side_effect=['1','先听解释','更正']),lambda s:None)
        self.assertEqual(forecast.update(self.folder)['fixed']['withdrawn'],1)
        m=atlas.update(self.folder,[])
        self.assertFalse(m['insights'])
        n=next(n for n in m['nodes'] if n['evidence'])
        self.assertEqual(n['status'],'touched')
        explore.local(self.folder,n['evidence'][0]['ref'],lambda s:'撤回',lambda s:None)
        self.assertEqual(atlas.update(self.folder,[])['turns'],0)
        self.assertNotIn(self.msg,(self.folder/'map.html').read_text(encoding='utf8'))

    def test_edit_reason(self):
        self.play(['同意',self.msg,'/map','修改','只是计划','保留','保存'],['好',self.draft])
        page=(self.folder/'map.html').read_text()
        self.assertIn('只是计划',page)
        self.assertNotIn('要回到原文',page)
        self.assertNotIn('先复核',page)

    def test_private_history_never_reused(self):
        self.play(['同意',self.msg,'/map','保留','','保存'],['好',self.draft])
        call=self.play(['同意','另一个主题','/stop'],['好'])
        self.assertNotIn(self.msg,str(call.call_args))

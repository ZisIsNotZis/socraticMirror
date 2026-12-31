import json
import unittest
from engine.dialogue import publish

class Comparison(unittest.TestCase):
    def setUp(self):
        self.reason='我会固定题目和提示，减少其他条件的影响。'
        self.draft=dict(request='示范',basis=self.reason,limit='',reply='假设准确率由 62% 到 71%，提升全来自新版本。')
        self.history=[dict(role='user',content=self.reason),
                      dict(role='assistant',content='假设版本和评分方法都变了，要怎样解释？'),
                      dict(role='user',content='没听懂，示范一下吧。')]
    def run_packet(self):
        return publish(json.dumps(self.draft),self.history)
    def test_unsupported_score(self):
        result=self.run_packet()
        for piece in ('撤掉',self.reason,'随机生成','同一套规则','波动'):
            self.assertIn(piece,result)
        self.assertNotIn('71%',result)
    def test_preserve_user_material(self):
        self.history[-1]['content']='请只用 62% 和 71% 示范。'
        self.assertEqual(self.run_packet(),self.draft['reply'])
    def test_no_borrowed_reason(self):
        self.history[0]['content']='不确定。'
        self.assertEqual(self.run_packet(),self.draft['reply'])
    def test_no_replacement_outside_scope(self):
        for key,value in [('request','解答'),('limit','随机性未排除'),('reply','假设花费 42 到 55 元。')]:
            old=self.draft[key]
            self.draft[key]=value
            self.assertEqual(self.run_packet(),self.draft['reply'])
            self.draft[key]=old

class ScoreEvidence(unittest.TestCase):
    def test_single_comparison(self):
        history=[dict(role='user',content='同一批 50 道题，保持条件相同。'),
                 dict(role='assistant',content='假设设置甲答对 38 题，乙答对 41 题。怎么看？'),
                 dict(role='user',content='给我示范一个谨慎的解释。')]
        raw=json.dumps(dict(request='示范',limit='单次波动',reply='波动肯定有 7 题。'))
        answer=publish(raw,history)
        for phrase in ('76%', '82%', '6 个百分点','波动多大得另测'):
            self.assertIn(phrase,answer)
        for text in ('请示范换算。','示范一下规则。','示范计算。','用 93 题示范。'):
            history[-1]['content']=text
            self.assertEqual(publish(raw,history),'波动肯定有 7 题。')

    def test_multiple_scores_not_mixed(self):
        h=[dict(role='user',content='同一组 20 题，我会分别报两次。'),
           dict(role='assistant',content='假设同一组 20 题上做两次记录。甲答对14、15题，乙答对13、14题。'),
           dict(role='user',content='请示范如何解释。')]
        packet=dict(request='示范',limit='有波动',reply='甲两次各多一题。')
        self.assertEqual(publish(json.dumps(packet),h),packet['reply'])

    def test_hypothetical_decimals(self):
        h=[dict(role='user',content='我想了解一次随机生成评测的分差。'),
           dict(role='assistant',content='假设两次结果为 0.63 和 0.55。'),
           dict(role='user',content='我会固定题目和提示，再跑几轮。'),
           dict(role='assistant',content='现有成绩说明什么？'),
           dict(role='user',content='示范一个例子，然后停。')]
        packet=dict(request='示范',limit='一次测量',reply='随机波动一般只有 0.02。')
        result=publish(json.dumps(packet),h)
        self.assertNotIn('0.02',result)
        self.assertIn('0.63 和 0.55',result)
        self.assertIn('波动多大得另测',result)
        h[-1]['content']='不用示范，我想换题。'
        self.assertEqual(publish(json.dumps(packet),h),packet['reply'])

    def test_actual_numbers_outrank_later_hypothesis(self):
        h=[dict(role='user',content='同一批 40 道题，同一评分表，每组各跑一次。'),
           dict(role='assistant',content='有具体数字吗？'),
           dict(role='user',content='甲答对 29 题，乙答对 32 题。'),
           dict(role='assistant',content='假设分差来自随机变化，你怎么看？'),
           dict(role='user',content='用原来的数字示范一下。')]
        packet=dict(request='示范',limit='只有一次',reply='随机波动往往就有 12 个百分点。')
        result=publish(json.dumps(packet),h)
        self.assertIn('72.5%',result)
        self.assertIn('7.5 个百分点',result)
        self.assertNotIn('12 个百分点',result)
        self.assertIn('你的记录',result)

    def test_length_not_rewritten_as_a_score(self):
        h=[dict(role='user',content='我会固定输入，检查生成的长度和得分。'),
           dict(role='assistant',content='假设两次生成分别是 20 字和 28 字。你怎么看？'),
           dict(role='user',content='我不确定，示范一下。')]
        raw=json.dumps(dict(request='示范',limit='可能是随机波动',reply='这两次长度不同。'))
        self.assertEqual(publish(raw,h),'这两次长度不同。')

import unittest
from engine import map_lines as lines


class Mapping(unittest.TestCase):
    def setUp(self):
        self.h=[dict(role='assistant',content='怎么查？'),dict(role='user',content='我会对照“原件”。')]
        self.good='E|2|citation_grounding|derive|知道回到来源\nM|先核对\nB|未查\nR|来源\nN|打开网页\nT|是否支持'

    def parse(self,s):
        return lines.compile_lines(self.h,s,'demo','test')

    def test_trace(self):
        a,b=self.parse(self.good)
        self.assertEqual(a['claims'][0]['quote'],self.h[-1]['content'])
        self.assertEqual(b['refs'],[a['id']])
        self.assertEqual(b['focus'],'citation_grounding')
        self.assertEqual(self.parse('NONE'),[])
        self.assertEqual(len(self.parse('E|2|latency|hint|听过')),1)

    def test_reject(self):
        for data in [self.good.replace('|2|','|1|'),self.good.replace('|2|','|user|'),
                     self.good.replace('derive','hint'),self.good.replace('derive','transfer'),
                     self.good.replace('citation_grounding','fake'),self.good+'|extra',
                     self.good.splitlines()[0]+'\n'+self.good,self.good+'\nextra']:
            with self.assertRaises(ValueError):
                self.parse(data)

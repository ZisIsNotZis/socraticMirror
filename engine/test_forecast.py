from pathlib import Path
import tempfile
import unittest
from engine import atlas,forecast


class ForecastTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        atlas.update(self.root,[dict(type='turn',id='t',scene='s',prompt='原题',text='有冲突',
            claims=[dict(node='kv_cache',kind='derive',quote='有冲突',why='示例')])])
        self.b=dict(id='b',type='baseline',prompt='新题',observable='主动提及缓存',source='fixed',without_map=.4)
        self.f=dict(id='f',type='forecast',target='b',refs=['t'],with_map=.8,reason='原话')
        self.o=dict(id='o',type='outcome',target='f',label='yes',quote='缓存',text='看看缓存',prompt='新题',unprompted=True,reason='明确提到')

    def record(self,e=None):
        return forecast.update(self.root,e)

    def test_paired_score_and_idempotence(self):
        for e in [self.b,self.f,self.o]:
            self.assertEqual(self.record(e),self.record(e))
        r=self.record()['fixed']
        self.assertEqual(r['scored'],1)
        self.assertAlmostEqual(r['improvement'],.32)
        self.assertNotIn('主动提及缓存',(self.root/'map.html').read_text(encoding='utf8'))

    def test_unscored_and_unknown(self):
        self.record(self.b)
        self.record(self.f)
        self.assertEqual(self.record()['fixed']['pending'],1)
        self.record(dict(self.o,label='unclear',unprompted=False))
        self.assertEqual(self.record()['fixed']['unclear'],1)
        self.assertIsNone(self.record()['fixed']['mean_brier'])

    def test_lock(self):
        for e in [self.f,self.o,[self.b,self.f],dict(self.b,without_map=True)]:
            with self.assertRaises(ValueError): self.record(e)
        self.record(self.b)
        for e in [dict(self.b,id='b2'),dict(self.f,refs=['fake'])]:
            with self.assertRaises(ValueError): self.record(e)
        self.record(self.f)
        for e in [dict(self.f,with_map=.2),dict(self.o,quote='改写'),dict(self.o,unprompted=False),dict(self.o,prompt='别的题')]:
            with self.assertRaises(ValueError): self.record(e)
        self.record(self.o)
        with self.assertRaises(ValueError): self.record(dict(self.o,id='o2',label='no'))

    def test_withdrawal_does_not_make_a_seen_question_new(self):
        atlas.update(self.root,[dict(type='withdraw',target='t',id='fix',reason='题意')])
        with self.assertRaisesRegex(ValueError,'题面'):
            self.record(dict(self.b,prompt=' 原题 '))

    def test_question_seen_between_predictions(self):
        self.record(self.b)
        atlas.update(self.root,[dict(type='turn',id='other',scene='example',prompt='新题',text='提示',
            claims=[dict(node='kv_cache',kind='hint',quote='提示',why='提示')]),
            dict(type='withdraw',id='fix',target='other',reason='误入档案')])
        with self.assertRaisesRegex(ValueError,'题面'):
            self.record(self.f)

    def test_withdrawal(self):
        for e in [self.b,self.f,self.o]:self.record(e)
        atlas.update(self.root,[dict(type='withdraw',target='t',id='fix',reason='题意')])
        self.assertEqual(self.record()['fixed']['withdrawn'],1)
        self.assertEqual(self.record()['fixed']['scored'],0)

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from engine import atlas,paired,forecast,prospect as p


class Paired(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        atlas.update(self.folder,[dict(id='u',type='turn',scene='旧题',prompt='旧题',text='等待',
            claims=[dict(node='latency',kind='derive',quote='等待',why='独立判断')])])

    def collect_in_original_order(self,ask):
        class OriginalOrder:
            def shuffle(self,items):
                pass
        with patch.object(p,'SystemRandom',return_value=OriginalOrder()):
            p.collect(self.folder,ask,lambda s:None)

    def test_prior_locked_before_display_and_scored_separately(self):
        def ask(q):
            if '同意' in q:
                return '同意'
            entries=p.ledger(self.folder)
            self.assertTrue(all('question_prior' in entries[p.key('b',i)] and
                                'question_adjusted' in entries[p.key('f',i)] for i in range(5)))
            return '一次回答'
        self.collect_in_original_order(ask)
        with self.assertRaises(KeyboardInterrupt):
            p.mark(self.folder,Mock(side_effect=['复核','y','','有',KeyboardInterrupt()]),lambda s:None)
        p.mark(self.folder,Mock(side_effect=['自评','n','','无','','','']),lambda s:None)
        r=p.summary(self.folder)
        groups=r['question_control']['by_reviewer']
        self.assertEqual(groups['复核']['adjusted'],1)
        self.assertEqual(groups['自评']['adjusted'],0)
        self.assertIsNone(groups['复核']['matching'])
        self.assertNotIn('一次回答',paired.describe(r))
        self.assertNotIn('question_prior',(self.folder/'map.html').read_text(encoding='utf8'))

    def test_partial_legacy_never_backfilled(self):
        q,observable,_=p.TASKS[0]
        forecast.update(self.folder,dict(type='baseline',id=p.key('b',0),prompt=q,observable=observable,
                        without_map=.5,source='fixed'))
        p.collect(self.folder,Mock(side_effect=['同意']+['/skip']*5),lambda s:None)
        p.mark(self.folder,lambda q:'复核',lambda s:None)
        self.assertIsNone(p.summary(self.folder)['question_control'])
        self.assertFalse(any('question_adjusted' in e for e in p.ledger(self.folder).values()))

    def test_single_question_dependence(self):
        for n in (1,5):
            same=paired.evaluate([(i,.5,.5,1) for i in range(n)])
            self.assertIn('无法检验',paired.caution(same['leave_one_out'],same['adjusted']))
        one=paired.evaluate([(1,.5,.7,1),(2,.5,.5,1),(3,.5,.5,0)])
        self.assertEqual(one['leave_one_out'][0],dict(omitted=1,gain=0))
        self.assertAlmostEqual(one['leave_one_out'][1]['gain'],.08)
        self.assertIn('一道题',paired.caution(one['leave_one_out'],1))
        both=paired.evaluate([(1,.5,.7,1),(2,.5,.7,0)])
        self.assertIn('反转',paired.caution(both['leave_one_out'],2))

    def test_rule_and_assignments(self):
        self.assertAlmostEqual(paired.adjust(.5),.7)
        out=paired.evaluate([(1,.5,.7,1),(2,.5,.5,0)])
        self.assertAlmostEqual(out['improvement'],.08)
        self.assertEqual(out['matching']['assignments'],2)
        self.assertEqual(out['matching']['as_good_or_better'],1)
        self.assertAlmostEqual(out['matching']['excess'],.1)
        with self.assertRaises(ValueError):
            paired.evaluate([(1,.5,.9,1)])
        with self.assertRaises(ValueError):
            paired.lookup([('changed','criterion',())])

    def test_withdrawn_evidence_excluded(self):
        p.collect(self.folder,Mock(side_effect=['同意']+['回答']*5),lambda s:None)
        p.mark(self.folder,Mock(side_effect=['复核']+['y','','出现']*5),lambda s:None)
        atlas.update(self.folder,[dict(id='x',type='withdraw',target='u',reason='误会')])
        r=p.summary(self.folder)
        self.assertEqual(r['withdrawn'],5)
        self.assertEqual(r['question_control']['by_reviewer'],{})

    def test_scope_locked_and_compared_on_same_answers(self):
        atlas.update(self.folder,[dict(id='w',type='turn',scene='另一题',prompt='其他情境',text='测量',
            claims=[dict(node='benchmarking',kind='derive',quote='测量',why='说明评测条件')])])
        def ask(q):
            if '同意' in q:
                return '同意'
            events=p.ledger(self.folder)
            self.assertTrue(all('narrow_adjusted' in events[p.key('f',i)] for i in range(5)))
            self.assertEqual(events[p.key('f',0)]['narrow_refs'],['u'])
            self.assertEqual(events[p.key('f',4)]['narrow_refs'],[])
            self.assertNotIn('narrow',q)
            return '回答'
        self.collect_in_original_order(ask)
        p.mark(self.folder,Mock(side_effect=['复核','y','','出现','','','','n','','未出现']),lambda s:None)
        r=p.summary(self.folder)
        g=r['scope_control']['复核']
        self.assertEqual(g['narrow']['scored'],2)
        self.assertEqual([c['question'] for c in g['changes']],[5])
        self.assertGreater(g['gain'],0)
        self.assertAlmostEqual(g['gain'],g['changes'][0]['gain']/2)
        self.assertAlmostEqual(g['gain'],g['narrow']['improvement']-
                               r['question_control']['by_reviewer']['复核']['improvement'])
        self.assertNotIn('narrow_adjusted',(self.folder/'map.html').read_text(encoding='utf8'))
        atlas.update(self.folder,[dict(type='withdraw',id='x',target='w',reason='更正')])
        self.assertIsNone(p.summary(self.folder)['scope_control']['复核']['gain'])
        self.assertIn('无法区分',p.describe(p.summary(self.folder)))

    def test_old_question_control_keeps_its_protocol(self):
        q,observable,_=p.TASKS[0]
        forecast.update(self.folder,dict(type='baseline',id=p.key('b',0),prompt=q,observable=observable,
            without_map=.5,source='fixed',method=paired.METHOD,question_prior=paired.lookup(p.TASKS)[0]))
        p.collect(self.folder,Mock(side_effect=['同意']+['/skip']*5),lambda s:None)
        p.mark(self.folder,lambda q:'复核',lambda s:None)
        self.assertIsNone(p.summary(self.folder)['scope_control'])
        self.assertFalse(any('narrow_adjusted' in e for e in p.ledger(self.folder).values()))

    def test_scope_rejects_missing_prediction(self):
        p.prepare(self.folder)
        entries=p.ledger(self.folder)
        del entries[p.key('f',2)]['narrow_adjusted']
        with self.assertRaisesRegex(ValueError,'不完整'):
            p.scope_report(entries,set())

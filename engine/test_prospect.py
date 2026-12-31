from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from engine import atlas,prospect as p

class Prospect(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)
        self.t=dict(id='t',type='turn',scene='s',prompt='其他题',text='首字等待',claims=[
            dict(node='latency',kind='derive',quote='首字等待',why='独立')])
        atlas.update(self.folder,[self.t])

    def play(self,inputs):
        class KeepOriginalOrder:
            def shuffle(self,items):
                pass
        with patch.object(p,'SystemRandom',return_value=KeepOriginalOrder()):
            p.collect(self.folder,Mock(side_effect=inputs),lambda x:None)

    def test_consent(self):
        self.play(['否'])
        self.assertEqual(p.ledger(self.folder),{})

    def test_session(self):
        class KeepOriginalOrder:
            def shuffle(self,items):
                pass
        output=[]
        def ask(q):
            if '同意' in q:
                return '同意'
            events=p.ledger(self.folder)
            self.assertEqual(len(events),10)
            self.assertNotIn('0.7',q)
            self.assertNotIn('0.5',q)
            return '核对记录'
        with patch.object(p,'SystemRandom',return_value=KeepOriginalOrder()):
            p.collect(self.folder,ask,output.append)
        self.assertNotIn('0.7',str(output))
        with self.assertRaises(ValueError):
            p.summary(self.folder)
        p.mark(self.folder,Mock(side_effect=['复核','y','','首次确认']+['n','','无关']*4),output.append)
        result=p.summary(self.folder)
        self.assertEqual(result['scored'],5)
        self.assertAlmostEqual(result['improvement'],.032)
        self.assertGreater(result['matching_gain'],0)
        self.assertEqual(result['reviewers'],['复核']*5)
        atlas.update(self.folder,[dict(type='withdraw',id='w',target='t',reason='纠正')])
        self.assertEqual(p.summary(self.folder)['withdrawn'],5)

    def test_interrupt_and_resume(self):
        with self.assertRaises(KeyboardInterrupt):
            self.play(['同意',KeyboardInterrupt()])
        with self.assertRaises(ValueError):
            p.answers(self.folder)
        self.play(['同意','/stop'])
        self.play(['同意','ok','/skip','/skip'])
        self.assertEqual(p.answers(self.folder)[2]['text'],'ok')
        with self.assertRaisesRegex(ValueError,'引文'):
            p.mark(self.folder,Mock(side_effect=['自评','y','虚构','出现']),lambda x:None)
        p.mark(self.folder,Mock(side_effect=['自评','']),lambda x:None)
        result=p.summary(self.folder)
        self.assertEqual(result['unclear'],5)
        self.assertIsNone(result['matching_gain'])

    def test_resume_skips_exposed_even_if_removed(self):
        self.play(['同意','/stop'])
        before=p.ledger(self.folder)
        atlas.update(self.folder,[dict(self.t,id='seen',prompt=' '+p.TASKS[1][0]+' '),
                                  dict(type='withdraw',id='remove',target='seen',reason='更正')])
        self.play(['同意','第三题','第四题','第五题'])
        self.assertIn('题面',p.answers(self.folder)[1]['skip'])
        self.assertIsNone(p.store(self.folder,1,'shown'))
        self.assertEqual(p.answers(self.folder)[2]['text'],'第三题')
        self.assertEqual(before,p.ledger(self.folder))
        p.mark(self.folder,Mock(side_effect=['自评','','','']),lambda x:None)
        self.assertEqual(p.summary(self.folder)['unclear'],5)

    def test_resume_after_map_correction_does_not_reveal_invalid_tasks(self):
        self.play(['同意','/stop'])
        atlas.update(self.folder,[dict(type='withdraw',id='w',target='t',reason='更正'),
                                  dict(self.t,id='replacement')])
        self.play(['同意'])
        for i in range(1,len(p.TASKS)):
            self.assertIsNone(p.store(self.folder,i,'shown'))
            self.assertIn('失效',p.answers(self.folder)[i]['skip'])
        p.mark(self.folder,Mock(side_effect=['自评']),lambda x:None)
        self.assertEqual(p.summary(self.folder)['withdrawn'],5)

    def test_cancelled_prediction_cannot_block_remaining_scores(self):
        self.play(['同意','/stop'])
        p.forecast.update(self.folder,dict(type='withdraw',id='cancel',target=p.key('f',1),reason='题面有误'))
        self.play(['同意','原答','/skip','/skip'])
        p.mark(self.folder,Mock(side_effect=['复核','n','','没有出现']),lambda x:None)
        self.assertNotIn(p.key('o',1),p.ledger(self.folder))
        result=p.summary(self.folder)
        self.assertEqual((result['withdrawn'],result['scored'],result['unclear']),(1,1,3))
        self.assertIsNone(result['reviewers'][1])

    def test_no_reward_for_hint(self):
        atlas.update(self.folder,[dict(type='withdraw',id='w',target='t',reason='纠正'),
            dict(self.t,id='u',claims=[dict(self.t['claims'][0],kind='hint')])])
        p.prepare(self.folder)
        self.assertEqual({e['with_map'] for e in p.ledger(self.folder).values() if e['type']=='forecast'},{.5})

    def test_second_blind_reversal(self):
        self.play(['同意','原答','原答','/skip','/skip','/skip'])
        p.mark(self.folder,Mock(side_effect=['自评','y','','首份理由','']),lambda x:None)
        original=p.ledger(self.folder)
        output=[]
        def review(inputs):
            p.mark(self.folder,Mock(side_effect=inputs),output.append,second=True)
        review(['退出'])
        self.assertFalse(output)
        with self.assertRaisesRegex(ValueError,'引文'):
            review(['独立复核','n','伪造','理由'])
        with self.assertRaises(KeyboardInterrupt):
            review(['独立复核','n','','第二份理由',KeyboardInterrupt()])
        self.assertIsNone(p.summary(self.folder)['comparison'])
        review(['独立复核','y','','有'])
        self.assertNotIn('首份理由',str(output))
        self.assertNotIn('0.7',str(output))
        self.assertEqual(original,p.ledger(self.folder))
        result=p.summary(self.folder)
        r=result['comparison']
        self.assertEqual((r['common'],r['agree']),(1,0))
        self.assertIn('逆转',p.describe(result))
        atlas.update(self.folder,[dict(type='withdraw',id='w',target='t',reason='纠正')])
        self.assertIsNone(p.summary(self.folder)['comparison'])

    def test_scope_reversal_uses_paired_judgments(self):
        atlas.update(self.folder,[dict(self.t,id='extra',text='评测',
            claims=[dict(node='benchmarking',kind='derive',quote='评测',why='独立')])])
        self.play(['同意','原答','/skip','/skip','/skip','另一答'])
        for who,code,second in [('自评','y',False),('独立复核','n',True)]:
            p.mark(self.folder,Mock(side_effect=[who,code,'','理由',code,'','理由']),lambda x:None,second=second)
        result=p.summary(self.folder)
        review=result['comparison']
        self.assertEqual(review['common'],2)
        # First question changes both map forecasts equally, cancelling in their difference.
        f=p.ledger(self.folder)[p.key('f',4)]
        broad,narrow=f['question_adjusted'],f['narrow_adjusted']
        self.assertGreater(broad,narrow)
        expected=sorted(((broad-y)**2-(narrow-y)**2)/2 for y in (0,1))
        self.assertEqual(review['scope_gain_range'],expected)
        self.assertIn('单概念相对三概念',p.describe(result))

    def test_live_answer_is_not_an_interruption(self):
        class KeepOriginalOrder:
            def shuffle(self,items):
                pass
        def first(prompt):
            if '同意' in prompt:
                return '同意'
            with self.assertRaisesRegex(ValueError,'另一窗口'):
                self.play(['同意','/stop'])
            question=int(prompt.split('原题 ')[1].split('/')[0])-1
            self.assertIsNone(p.store(self.folder,question,'answer'))
            return '真实回答' if '1/5' in prompt else '/stop'
        with patch.object(p,'SystemRandom',return_value=KeepOriginalOrder()):
            p.collect(self.folder,first,lambda s:None)
        self.assertEqual(p.store(self.folder,0,'answer'),dict(text='真实回答'))
        self.play(['同意']+['/skip']*3)
        self.assertEqual(p.answers(self.folder)[0],dict(text='真实回答'))

    def test_new_profile_locks_random_order_and_labels_original_question(self):
        class Reverse:
            def shuffle(self,items):
                items.reverse()
        seen=[]
        def first(prompt):
            if '同意' in prompt:
                return '同意'
            seen.append(prompt)
            if len(seen)==2:
                raise KeyboardInterrupt()
            return '回答原题五'
        with patch.object(p,'SystemRandom',return_value=Reverse()):
            with self.assertRaises(KeyboardInterrupt):
                p.collect(self.folder,first,lambda s:None)
        locked=p.question_order(self.folder)
        self.assertEqual(locked,list(reversed(range(len(p.TASKS)))))
        self.assertIn('1/5　原题 5/5',seen[0])
        record=p.store(self.folder,0,'order')
        self.assertEqual(record['method'],'system-random-v1')
        def resume(prompt):
            self.assertNotIn('原题 5/5',prompt)
            if '同意' in prompt:
                return '同意'
            return '/skip'
        with patch.object(p,'SystemRandom',side_effect=AssertionError('resume must not redraw')):
            p.collect(self.folder,resume,lambda s:None)
        self.assertEqual(p.question_order(self.folder),locked)
        rows=p.answers(self.folder)
        self.assertEqual(rows[4],dict(text='回答原题五'))
        self.assertIn('skip',rows[3])  # Shown before interruption; cannot be answered again.
        p.mark(self.folder,Mock(side_effect=['自评','y','','看到了']),lambda s:None)
        events=p.ledger(self.folder)
        for position,question in enumerate(locked,1):
            outcome=events[p.key('o',question)]
            self.assertEqual(outcome['sequence_position'],position)
            self.assertEqual(outcome['question_index'],question+1)
            self.assertEqual(outcome['prompt'],p.TASKS[question][0])

    def test_registered_protocol_keeps_original_order_and_evidence(self):
        p.prepare(self.folder)
        before=p.ledger(self.folder)
        self.play(['同意']+['/skip']*5)
        self.assertEqual(p.ledger(self.folder),before)
        self.assertEqual(p.question_order(self.folder),list(range(len(p.TASKS))))
        self.assertEqual(p.store(self.folder,0,'order')['method'],'legacy-fixed-v1')

    def test_terminated_process_releases_guard(self):
        import subprocess
        import sys
        code="""
from engine import prospect
from pathlib import Path
import sys
def ask(prompt):
    if '同意' in prompt:
        return '同意'
    print('shown',flush=True)
    return input()
prospect.collect(Path(sys.argv[1]),ask,lambda s:None)
"""
        with subprocess.Popen([sys.executable,'-c',code,str(self.folder)],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,text=True,cwd=atlas.ROOT) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),'shown')
                with self.assertRaisesRegex(ValueError,'另一窗口'):
                    self.play(['同意','/stop'])
            finally:
                child.kill()
                child.wait(timeout=10)
        order=p.question_order(self.folder)
        self.play(['同意','第二题']+['/skip']*3)
        rows=p.answers(self.folder)
        self.assertIn('skip',rows[order[0]])
        self.assertEqual(rows[order[1]],dict(text='第二题'))

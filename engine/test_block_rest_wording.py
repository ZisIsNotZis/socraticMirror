#!/usr/bin/env python3
"""Locks the block-exhausted branch: close stops the block, no extra question,
and the host has an explicit rest phrasing to copy instead of inventing one."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session as engine
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
QUOTA_WORDS = ('额度', '配额', '上限')


def package():
    return {'version': 1, 'domain': 'fixture', 'concepts': [
        {'id': 'z', 'name': '测试概念', 'cluster': 'test', 'importance': 'high',
         'requires': [], 'source': {'type': 'fixture', 'confidence': 'low'}}],
        'episodes': [{'id': 'one', 'title': '小调查', 'format': 'thought_experiment',
                      'concepts': ['z'], 'opening': '你想先看什么资料？',
                      'world': {'facts': {'setting': '这是一个虚构的小实验。'}, 'observations': []},
                      'rubric': [{'concept_id': 'z', 'dimension': 'mechanism', 'criterion': '说明关系',
                                  'acceptable_alternatives': ['等价推理']}],
                      'resolution': {'answer': '关系是相加。', 'why': 'a 来自 b 和 c。',
                                     'limits': '仅适用当前设定。'},
                      'source_refs': ['fixture: fabricated test only']}]}


class BlockExhaustedRestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'deck.json'
        engine.write_json(self.path, package())
        self.state = engine.initialize(self.path, goal='轻松地看看', max_episodes=1)
        self.counter = 0

    def event(self, kind, **values):
        self.counter += 1
        self.state, receipt = engine.apply_event(self.state, {'id': 'e%d' % self.counter,
                                                              'type': kind, **values})
        return receipt

    def finish_single_block(self):
        self.event('open', episode_id='one')
        answer = self.event('answer', text='我会把两个输入相加')
        del answer
        aid = self.state['episodes'][0]['turns'][-1]['id']
        self.event('evidence', answer_id=aid, concept_id='z', dimension='mechanism',
                   result='supported', quote='两个输入相加', reason='表达了关系')
        return self.event('close', reason='sufficient', summary='推出相加关系')

    def test_block_exhausted_close_rests_and_reopens_nothing(self):
        receipt = self.finish_single_block()
        self.assertEqual('complete', self.state['phase'])
        self.assertEqual('rest', receipt['next_action'])
        # Whatever the wording, a finished block must not silently open another
        # question. (Current engine rejects via the phase guard in open, so the
        # 'block budget reached' require is not the one that fires.)
        with self.assertRaises(ValueError):
            engine.apply_event(self.state, {'id': 'reopen', 'type': 'open', 'episode_id': 'one'})
        self.assertEqual('complete', self.state['phase'])

    def test_rest_receipt_carries_no_quota_language(self):
        receipt = self.finish_single_block()
        text = json.dumps(receipt, ensure_ascii=False)
        for word in QUOTA_WORDS:
            self.assertNotIn(word, text)
        # The engine deliberately says nothing here, so the host role file must
        # hand the host a phrasing to copy for this exact branch.
        examiner = (ROOT / 'references' / 'examiner.md').read_text(encoding='utf-8')
        self.assertIn('`next_action` 为 `rest`', examiner)
        self.assertIn('`extend`', examiner)


if __name__ == '__main__':
    unittest.main()

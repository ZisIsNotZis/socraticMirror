import json
import unittest
from pathlib import Path

from engine import atlas, dialogue


class ObservedMentionTests(unittest.TestCase):
    def test_reported_observation_has_observation_source_without_independence(self):
        history = [
            {'role': 'user', 'content': '封闭测试里新版本 100 道题答对 84 道，旧版答对 79 道，这是我看到的结果。'}
        ]
        draft = {
            'entries': [{
                'turn': 1,
                'node': 'benchmarking',
                'kind': 'mention',
                'stage': 'observed',
                'move': '提及',
                'evidence': history[0]['content'],
            }],
            'insight': None,
        }

        events = dialogue.compile_draft(history, json.dumps(draft, ensure_ascii=False), 'observed', 'synthetic', practice=True)
        claim = events[0]['claims'][0]

        self.assertEqual(claim['kind'], 'mention')
        self.assertEqual(claim['stage'], 'observed')
        self.assertEqual(claim['branches'], [{'move': '观察', 'span': history[0]['content']}])
        self.assertIn('实际看到的结果', claim['why'])
        self.assertFalse(atlas.independent(claim))
        self.assertFalse(any(event['type'] == 'insight' for event in events))

    def test_preview_distinguishes_observed_report_from_independent_reasoning(self):
        source = (Path(__file__).with_name('chat.html')).read_text(encoding='utf8')
        self.assertIn("claim.kind === 'mention' && claim.stage === 'observed'", source)
        self.assertIn('你报告了实际观察，这不代表独立推理', source)


if __name__ == '__main__':
    unittest.main()

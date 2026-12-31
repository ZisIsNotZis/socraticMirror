import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from engine import atlas, mapping, records


class DependencyScopeTests(unittest.TestCase):
    def setUp(self):
        self.nodes = atlas.graph()
        self.turn = {
            'id': 'turn-1', 'type': 'turn', 'scene': 'queue', 'prompt': '解释两点',
            'text': '吞吐描述处理量。延迟描述等待时间。',
            'claims': [
                {'node': 'throughput', 'kind': 'explain', 'quote': '吞吐描述处理量', 'why': '定义处理量'},
                {'node': 'latency', 'kind': 'explain', 'quote': '延迟描述等待时间', 'why': '定义等待时间'},
            ],
        }

    @staticmethod
    def summary(identifier, node):
        return {'id': identifier, 'type': 'insight', 'refs': ['turn-1'], 'deps': [{'ref': 'turn-1', 'node': node}],
                'focus': node, 'model': identifier, 'boundary': '范围待核实', 'reason': '理由',
                'next': '下一步', 'test': '检验'}

    def test_correcting_other_claim_preserves_only_scoped_inference(self):
        original = copy.deepcopy(self.turn)
        events = [original, self.summary('sum-throughput', 'throughput'),
                  self.summary('sum-latency', 'latency')]
        revised = records.edit_claim(original, {
            'index': 1, 'kind': 'explain', 'stage': 'unspecified', 'node': 'latency',
            'quote': '延迟描述等待时间', 'why': '更正后的等待时间定义',
        })
        events += [{'id': 'withdraw-1', 'type': 'withdraw', 'target': 'turn-1', 'reason': '更正'}, revised]

        model = atlas.build(self.nodes, events)
        self.assertEqual(['sum-throughput'], [s['id'] for s in model['insights']])
        self.assertEqual(revised['id'], model['insights'][0]['deps'][0]['ref'])

    def test_legacy_unscoped_inference_is_not_kept_after_correction(self):
        original = copy.deepcopy(self.turn)
        legacy = dict(self.summary('legacy', 'throughput'))
        legacy.pop('deps')
        revised = records.edit_claim(original, {
            'index': 1, 'kind': 'explain', 'stage': 'unspecified', 'node': 'latency',
            'quote': '延迟描述等待时间', 'why': '更正后的等待时间定义',
        })
        events = [original, legacy,
                  {'id': 'withdraw-1', 'type': 'withdraw', 'target': 'turn-1', 'reason': '更正'}, revised]
        self.assertFalse(atlas.build(self.nodes, events)['insights'])

    def test_generated_summary_survives_unrelated_correction_save_reopen_and_download(self):
        history = [
            {'role': 'user', 'content': '吞吐描述处理量。'},
            {'role': 'assistant', 'content': '继续。'},
            {'role': 'user', 'content': '延迟描述等待时间。'},
        ]
        draft = {
            'entries': [
                {'turn': 1, 'node': 'throughput', 'kind': 'explain', 'quote': '吞吐描述处理量', 'why': '解释处理量'},
                {'turn': 3, 'node': 'latency', 'kind': 'explain', 'quote': '延迟描述等待时间', 'why': '解释等待时间'},
            ],
            'insight': {'turns': [1], 'model': '先分清处理量和等待时间', 'boundary': '仅依据吞吐说明',
                        'focus': 'throughput', 'reason': '避免混淆指标', 'next': '举一个并行例子', 'test': '比较个人等待'},
        }
        events = mapping.compile_draft(history, json.dumps(draft, ensure_ascii=False), 'synth', 'synthetic')
        with TemporaryDirectory() as temp:
            folder = Path(temp) / 'atlas'
            saved = atlas.update(folder, events)
            self.assertEqual([{'ref': 'synth-1', 'node': 'throughput'}], saved['insights'][0]['deps'])
            opened = records.manage(folder, {'operation': 'open'})
            revised = records.manage(folder, {
                'operation': 'correct', 'revision': opened['revision'], 'confirm': True,
                'target': 'synth-3', 'index': 0, 'kind': 'explain', 'stage': 'unspecified',
                'node': 'latency', 'quote': '延迟描述等待时间', 'why': '本人更正后的等待时间定义',
            })
            self.assertEqual(['synth-summary'], [s['id'] for s in revised['insights']])
            self.assertEqual('synth-1', revised['insights'][0]['deps'][0]['ref'])
            reopened = records.manage(folder, {'operation': 'open'})
            self.assertEqual(revised['insights'], reopened['insights'])
            self.assertEqual(revised['revision'], reopened['revision'])
            downloaded = records.manage(folder, {'operation': 'download', 'revision': reopened['revision']}).decode('utf8')
            self.assertIn('先分清处理量和等待时间', downloaded)
            self.assertIn('本人更正后的等待时间定义', downloaded)
            self.assertNotIn('解释等待时间', downloaded)

    def test_forged_or_mismatched_dependencies_are_rejected(self):
        events = [copy.deepcopy(self.turn)]
        invalid = self.summary('bad', 'throughput')
        invalid['deps'] = [{'ref': 'turn-1', 'node': 'continuous_batching'}]
        with self.assertRaises(ValueError):
            atlas.build(self.nodes, events + [invalid])
        invalid = self.summary('bad-ref', 'throughput')
        invalid['deps'] = [{'ref': 'missing', 'node': 'throughput'}]
        with self.assertRaises(ValueError):
            atlas.build(self.nodes, events + [invalid])


if __name__ == '__main__':
    unittest.main()

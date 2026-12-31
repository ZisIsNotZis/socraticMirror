import copy
import json
from pathlib import Path
import tempfile
import unittest
from engine import atlas


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = atlas.graph()
        cls.fixture = json.loads((atlas.ROOT/'data/atlas_example.json').read_text(encoding='utf8'))

    def setUp(self):
        self.events = copy.deepcopy(self.fixture)

    def states(self):
        return {n['id']:n['status'] for n in atlas.build(self.graph,self.events)['nodes']}

    def test_empty_and_no_prerequisite_propagation(self):
        blank = atlas.build(self.graph,[])
        self.assertEqual({'unknown':len(self.graph)},blank['counts'])
        self.assertEqual(set(atlas.AREAS),{n['cluster'] for n in blank['nodes']})
        states = self.states()
        self.assertEqual('unknown',states['multihead_attention'])
        self.assertEqual('applied',states['kv_cache'])
        self.assertEqual('touched',states['continuous_batching'])
        self.assertEqual('check',states['latency'])
        self.assertEqual('supported',states['prefix_caching'])

    def test_repeated_scene_or_hint_does_not_establish_transfer(self):
        self.events[1]['scene'] = self.events[0]['scene']
        self.assertEqual('supported',self.states()['kv_cache'])
        self.events[1]['scene'] = 'new'
        self.events[0]['claims'][0]['kind'] = 'hint'
        self.assertEqual('supported',self.states()['kv_cache'])

    def test_contradiction_visible_and_correction_invalidates_summary(self):
        self.events.append(dict(id='new',type='turn',scene='s',prompt='问',text='等多久',
                                claims=[dict(node='latency',kind='explain',quote='等多久',why='口径')]))
        self.assertEqual('check',self.states()['latency'])
        self.events.append(dict(type='withdraw',id='fix',target='c',reason='歧义'))
        self.assertEqual('supported',self.states()['latency'])
        self.assertFalse(atlas.build(self.graph,self.events)['insights'])

    def test_unfounded_claims_rejected(self):
        for change in ({'node':'invented'},{'quote':'杜撰'},{'kind':'limit'},{'kind':'guess'}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                events=copy.deepcopy(self.fixture)
                events[0]['claims'][0].update(change)
                atlas.build(self.graph,events)
        self.events[-1]['refs']=['d']
        with self.assertRaises(ValueError):
            self.states()

    def test_atomic_retry_and_local_export(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            self.events[0]['prompt']='</script><script>alert(1)</script>'
            m=atlas.update(root,self.events)
            self.assertEqual(m,atlas.update(root,self.events))
            self.assertNotIn('<script>alert',(root/'map.html').read_text(encoding='utf8'))
            with self.assertRaises(ValueError):
                atlas.update(root,[dict(type='withdraw',id='z',target='c',reason='误读'),
                                   dict(self.events[0],text='different')])
            self.assertEqual(m,atlas.update(root,[]))
            self.assertEqual(4,m['turns'])

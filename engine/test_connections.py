from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from engine import atlas, connections
import explore


class TestConnections(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.events=atlas.example_events()
        self.link=self.events[-1]

    def apply(self,*batch):
        return atlas.update(self.folder,list(batch))

    def test_independent_and_different_scenes(self):
        for ref,node in [('d','continuous_batching'),('c','latency'),('a','attn_scaled_dot_product'),
                         ('a','kv_cache'),('x','kv_cache')]:
            anchors=[self.link['anchors'][0],dict(ref=ref,node=node)]
            with self.assertRaises(ValueError):
                self.apply(*self.events[:-1],dict(self.link,anchors=anchors))
        self.assertEqual(self.apply()['turns'],0)
        self.events[0]['scene']=self.events[1]['scene']
        with self.assertRaises(ValueError):
            self.apply(*self.events)

    def test_replay_no_promotion_and_disconnect(self):
        before=self.apply(*self.events[:-1])
        m=self.apply(self.link)
        self.assertEqual(before['counts'],m['counts'])
        self.assertEqual(self.apply(self.link),m)
        with self.assertRaises(ValueError):
            self.apply(dict(self.link,id='other',anchors=self.link['anchors'][::-1]))
        connections.edit(self.folder,'example-link',lambda q:'解除',lambda s:None)
        self.assertEqual(self.apply(),before)

    def test_changes_invalidate_only_dependent_links(self):
        other=dict(self.link,id='additional',relation='另一条联系',anchors=[self.link['anchors'][0],dict(ref='c',node='throughput')])
        self.apply(*self.events,other)
        m=self.apply(dict(self.events[0],id='new',scene='第三种情境'))
        self.assertFalse(m['insights'])
        self.assertEqual(len(m['connections']),2)
        m=self.apply(dict(id='remove',type='withdraw',target='b',reason='题面含糊'))
        self.assertEqual([x['id'] for x in m['connections']],['additional'])
        self.assertNotIn(self.link['relation'],(self.folder/'map.html').read_text(encoding='utf8'))
        explore.correct(self.folder,'a',Mock(side_effect=['1','更正','','更正']),lambda s:None)
        self.assertEqual(self.apply()['connections'],[])
        self.assertNotIn(self.link['relation'],(self.folder/'map.html').read_text(encoding='utf8'))

    def test_cli_select_and_cancel(self):
        m=self.apply(*self.events[:-1])
        opts=connections.available(m)
        numbers=' '.join(str(i) for i,(n,e) in enumerate(opts,1) if n['id']=='kv_cache')
        for confirm,count in [('',0),('连接',1)]:
            connections.edit(self.folder,ask=Mock(side_effect=[numbers,'联系</script>','边界',confirm]),
                             show=lambda s:None)
            self.assertEqual(len(self.apply()['connections']),count)
        self.assertNotIn('联系</script>',(self.folder/'map.html').read_text(encoding='utf8'))

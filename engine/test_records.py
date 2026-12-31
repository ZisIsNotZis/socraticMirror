from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from engine import atlas, records
from browser_host import Session


class LocalReview(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)/'test'
        self.events=atlas.example_events()

    def test_local_read_and_privacy(self):
        s=Session(self.folder,local_only=True)
        self.assertFalse(records.manage(self.folder,dict(operation='open'))['turns'])
        self.assertFalse(self.folder.exists())
        atlas.update(self.folder,self.events)
        self.assertNotIn(self.events[0]['text'],str(s.state()))
        with self.assertRaises(ValueError):
            s.run(dict(version=0,action='chat',consent=True,text='不要发送'))

    def test_revise_stale_and_retract(self):
        self.events[0]['claims'][0]['branches']=[
            {'move':'解释','span':'旧理由一'}, {'move':'区分','span':'旧理由二'}]
        atlas.update(self.folder,self.events)
        def change(view,op,**kwargs):
            return records.manage(self.folder,dict(operation=op,revision=view['revision'],confirm=True,**kwargs))
        v=records.manage(self.folder,dict(operation='open'))
        s=v['insights'][0]
        changes={k:s[k] for k in records.INSIGHT_FIELDS}
        changes['model']='本人更正'
        v2=change(v,'revise',target=s['id'],**changes)
        self.assertEqual(v2['insights'][0]['model'],'本人更正')
        with self.assertRaises(ValueError):
            change(v,'withdraw',target='a')
        c=self.events[0]['claims'][0]
        args=dict(index=0,target='a',**c)
        args.update(stage='guess',why='本人更正后的理由')
        with self.assertRaises(ValueError):
            change(v2,'correct',**dict(args,quote='伪造'))
        v3=change(v2,'correct',**args)
        self.assertFalse(v3['insights'] or v3['connections'])
        t=v3['turns'][0]
        self.assertEqual(len(t['claims']),2)
        self.assertFalse(t['claims'][0]['independent'])
        self.assertEqual(t['claims'][0]['why'],'本人更正后的理由')
        self.assertNotIn('branches',t['claims'][0])
        self.assertFalse(v3['insights'] or v3['connections'])
        self.assertIn('尚属猜想',change(v3,'download').decode())
        v4=change(v3,'withdraw',target=t['id'])
        self.assertNotIn(c['quote'],change(v4,'download').decode())
        self.assertEqual(len(v4['turns']),3)

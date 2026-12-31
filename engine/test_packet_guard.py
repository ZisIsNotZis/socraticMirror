import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
WORKSPACE=ROOT.parent
sys.path.insert(0,str(ROOT))
from browser_host import Session
from engine import dialogue
from explore import chat
from calibration.mirror import client


def conversation_from_record(record):
    raw=json.loads(record['body']['messages'][-1]['content'])
    result=[]
    for turn in raw.get('以往对话',[]):
        result.extend([{'role':'user','content':turn['本人']},
                       {'role':'assistant','content':turn['主持回应']}])
    result.append({'role':'user','content':raw['本人现在说']})
    return result


class PacketGuardTests(unittest.TestCase):
    def test_internal_fields_reject_order_blank_and_after_long_prefix(self):
        text='\n'.join(['普通说明行']*24+['reply: 结果','','request: 解答','basis: 依据','limit: 边界'])
        with self.assertRaises(ValueError):
            dialogue.publish(text)
        mixed='request: 解答\n普通说明\nbasis: 依据\nlimit: 边界'
        with self.assertRaises(ValueError):
            dialogue.publish('```text\nrequest: x\nbasis: y\nlimit: z')
        with self.assertRaises(ValueError):
            dialogue.publish(mixed)

    def test_single_field_prose_and_code_are_allowed(self):
        self.assertEqual(dialogue.publish('basis: 这是一行普通解释。'),'basis: 这是一行普通解释。')
        prose='可以把 request: 作为字段名讨论，也可以提及 basis:，这只是说明。'
        self.assertEqual(dialogue.publish(prose),prose)
        code='```python\nrequest: str = "go"\nbasis: str = "why"\nlimit: str = "scope"\nreply: str = "done"\n```'
        self.assertEqual(dialogue.publish(code),code)
        source='request = make_request()\nbasis = estimate(data)\nlimit = 16\nreply = render()'
        self.assertEqual(dialogue.publish(source),source)

    @patch.object(client, "ENDPOINTS", ("first.invalid","second.invalid"))
    def test_client_endpoint_order_and_fallback(self):
        self.assertEqual(client.ENDPOINTS,('first.invalid','second.invalid'))
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({'model':'default','choices':[{'message':{'content':'ok'},'finish_reason':'stop'}],'usage':{'total_tokens':1}}).encode()
        class Opener:
            def __init__(self): self.hosts=[]
            def open(self,request,timeout):
                self.hosts.append(request.full_url)
                if len(self.hosts)==1: raise ConnectionRefusedError()
                return Response()
        opener=Opener(); payload=json.dumps({'model':'default','messages':[]}).encode()
        preferred=client._preferred
        with patch.dict(client.os.environ,MIRROR_API_KEY='synthetic'), \
             patch.object(client.urllib.request,'build_opener',return_value=opener), \
             patch.object(client.time,'sleep',return_value=None), \
             patch.object(client.random,'uniform',return_value=0):
            client._preferred=0
            result=client.complete(payload,'synthetic-key')
        client._preferred=preferred
        self.assertEqual(result['choices'][0]['message']['content'],'ok')
        self.assertIn('first.invalid:8080',opener.hosts[0])
        self.assertIn('second.invalid:8080',opener.hosts[1])

    def test_frozen_v4_records_through_actual_cli_and_browser_backend(self):
        folder=ROOT/'engine/fixtures/optional-v4'
        paths=sorted(folder.glob('*.json'))
        if not folder.is_dir():
            self.skipTest('Optional local V4 corpus unavailable. Synthetic retry test runs independently.')
        self.assertEqual(len(paths),16)
        with tempfile.TemporaryDirectory(prefix='packet-guard-') as td:
            tmp=Path(td)
            for path in paths:
                record=json.loads(path.read_text(encoding='utf-8'))
                messages=conversation_from_record(record)
                raw=record['result']['text']
                middle=[messages[i+1]['content'] for i,m in enumerate(messages[:-1])
                        if m['role']=='user' and messages[i+1]['role']=='assistant']
                # Terminal command loop with exact synthetic history and saved raw final response.
                answers=['同意']+[m['content'] for m in messages if m['role']=='user']+['/stop']
                shown=[]; count=0
                def terminal_call(_):
                    nonlocal count
                    result=middle[count] if count<len(middle) else raw
                    count+=1
                    return result
                chat(tmp/path.stem,ask=lambda _:answers.pop(0),show=shown.append,
                     call=terminal_call,protocol=dialogue)
                try:
                    accepted=dialogue.publish(raw,messages)
                except ValueError:
                    accepted=None
                if accepted is not None:
                    self.assertIn(accepted,shown)
                else:
                    self.assertTrue(any('本轮未加入对话' in x for x in shown))
                # Browser backend session with injected call function, no HTTP server/browser.
                index=0
                def browser_call(_):
                    nonlocal index
                    result=middle[index] if index<len(middle) else raw
                    index+=1
                    return result
                session=Session(tmp/('browser-'+path.stem),browser_call,protocol=dialogue)
                state=None
                for m in messages:
                    if m['role']=='user':
                        state=session.run({'action':'chat','version':session.version,'consent':True,'text':m['content']})
                self.assertIsNotNone(state)
                if accepted:
                    self.assertEqual(state['history'][-1],{'role':'assistant','content':accepted})
                else:
                    self.assertTrue(state['error'])

    def test_retry_keeps_old_turn_and_next_request_uses_successful_retry(self):
        previous_user='我把稳定暂定为损失曲线波动。'
        previous_reply='记下该定义，当前没有对照结果。'
        retried_user='只记下 top-k 采样，不展开。'
        next_user='接着沿用刚才的定义。'
        malformed='request: 解答\nbasis: 内部\nlimit: 无\nreply: 泄漏'
        valid=json.dumps({'request':'收束','basis':retried_user,'limit':'','reply':'记下了。'},ensure_ascii=False)
        final=json.dumps({'request':'解答','basis':next_user,'limit':'','reply':'我会沿用刚才记录的定义。'},ensure_ascii=False)
        with tempfile.TemporaryDirectory(prefix='retry-guard-') as td:
            queue=[previous_reply,malformed,valid,final]; requests=[]
            def call(messages): requests.append(messages); return queue.pop(0)
            session=Session(Path(td)/'browser',call,protocol=dialogue)
            state=session.run({'action':'chat','version':session.version,'consent':True,'text':previous_user})
            old=state['history'][:]
            state=session.run({'action':'chat','version':session.version,'consent':True,'text':retried_user})
            self.assertTrue(state['error']); self.assertEqual(state['history'],old)
            state=session.run({'action':'chat','version':session.version,'consent':True,'text':retried_user})
            expected=old+[{'role':'user','content':retried_user},{'role':'assistant','content':'记下了。'}]
            self.assertEqual(state['history'],expected)
            state=session.run({'action':'chat','version':session.version,'consent':True,'text':next_user})
            transcript=json.loads(requests[-1][-1]['content'])
            self.assertEqual(transcript['以往对话'],[
                {'本人':previous_user,'主持回应':previous_reply},
                {'本人':retried_user,'主持回应':'记下了。'}])
            self.assertEqual(transcript['本人现在说'],next_user)
            self.assertFalse(state['error'])
            terminal_queue=[previous_reply,malformed,valid,final]
            terminal_requests=[]
            terminal_inputs=['同意',previous_user,retried_user,retried_user,next_user,'/stop']
            terminal_shown=[]
            def terminal_call(messages):
                terminal_requests.append(messages)
                return terminal_queue.pop(0)
            chat(Path(td)/'terminal',ask=lambda _:terminal_inputs.pop(0),show=terminal_shown.append,
                 call=terminal_call,protocol=dialogue)
            self.assertEqual(terminal_requests[1],terminal_requests[2])
            terminal_next=json.loads(terminal_requests[3][-1]['content'])
            self.assertEqual(terminal_next['以往对话'],transcript['以往对话'])
            self.assertEqual(terminal_next['本人现在说'],next_user)

if __name__=='__main__':
    unittest.main()

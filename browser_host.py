"""One ephemeral conversation per loopback server."""
import argparse
import json
import hashlib
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from engine import note, records
from calibration.mirror.model import MODEL
from explore import IncompleteReply, ROOT, atlas, generate, mapping, normalize

EDIT = records.INSIGHT_FIELDS


class Session:
    def __init__(self, folder, call=generate, *, local_only=False, protocol=None):
        self.folder, self.call = folder, call
        self.local_only = local_only
        self.system = dict(role='system', content=(ROOT/'SKILL.md').read_text(encoding='utf8')+
                           '\n你没有文件工具。生成地图由用户点击整理地图操作。请勿声称已经保存。')
        self.protocol = protocol
        if protocol:
            self.system = protocol.host()
        self.originals = []
        self.failed = None
        self.concepts = {k:[n['name'], *n['aliases']] for k,n in atlas.graph().items()}
        self.lock = threading.Lock()
        self.version = 0
        self.busy = self.saved = False
        self.started = None
        self.cancel = None
        self.last_error = ''
        self.history = []
        self.traces = []
        self.map_trace = self.previous_trace = None
        self.draft = None
        self.notes = {}
        self.scene = '对话 '+secrets.token_hex(8)

    def review(self):
        if not self.notes:
            return self.draft
        view = dict(self.draft or {})
        events = view.get('events', [])
        turns = {int(e['id'].split('-')[-1]):e for e in events if e['type']=='turn'}
        replaced = {e['id'] for i,e in turns.items() if i in self.notes}
        turns.update(self.notes)
        summaries = [e for e in events if e['type']=='insight']
        retained = [e for e in summaries if replaced.isdisjoint(e['refs'])]
        view['events'] = [turns[i] for i in sorted(turns)] + retained
        view['summary_removed'] = len(retained)!=len(summaries)
        return view

    def request_body(self, data):
        with self.lock:
            if data.get('version') != self.version:
                raise ValueError()
            index = data.get('index')
            if index == 'failed' and self.failed:
                body,reply,finish = self.failed
                return dict(body=body.decode('utf8'),sha256=hashlib.sha256(body).hexdigest(),
                            reply=reply,finish=finish)
            if index == 'draft':
                body = self.map_trace
            elif index == 'previous':
                body = self.previous_trace
            elif type(index) is int and 0 <= index < len(self.traces):
                body = self.traces[index]
            else:
                raise ValueError()
            if body is None:
                raise ValueError()
            record = dict(body=body.decode('utf8'),sha256=hashlib.sha256(body).hexdigest())
            if type(index) is int:
                record['reply'] = self.originals[index]
            return record

    def state(self, error=''):
        return dict(version=self.version, concepts=self.concepts, history=self.history[:], system=self.system,
                    kinds=atlas.KINDS, stages=atlas.STAGES, local_only=self.local_only,
                    failed_request=self.failed is not None,
                    can_relabel_node=True, previous_captured=self.previous_trace is not None,
                    captured=[v is not None for v in self.traces], map_captured=self.map_trace is not None,
                    busy=self.busy, elapsed=int(time.monotonic()-self.started) if self.busy else 0,
                    saved=self.saved, draft=self.review(), error=error or self.last_error,
                    path=str(self.folder/'map.html'))

    def save(self, data):
        selected = data.get('selected')
        draft = self.review()
        if not draft or not isinstance(selected, list) or not selected or data.get('confirm') is not True:
            raise ValueError()
        kept = [e for e in draft['events'] if e['id'] in selected]
        if len(kept) != len(selected):
            raise ValueError()
        reasons = data.get('reasons', {})
        editable = {e['id']: e for e in kept if e['type']=='turn' and not e.get('manual')}
        if not isinstance(reasons, dict) or not reasons.keys() <= editable.keys():
            raise ValueError()
        labels = data.get('labels', {})
        if not isinstance(labels, dict) or not labels.keys() <= editable.keys():
            raise ValueError()
        changed = set()
        for key in reasons.keys() | labels.keys():
            claim = editable[key]['claims'][0]
            value = reasons.get(key, claim['why'])
            if not isinstance(value, str) or not value.strip():
                raise ValueError()
            new = dict(claim, why=value.strip())
            if key in labels:
                label = labels[key]
                if (not isinstance(label, dict) or set(label) not in ({'stage','kind'},{'stage','kind','node'}) or
                        label['kind'] not in note.KINDS.values() or
                        not isinstance(label['stage'], str) or label['stage'] not in atlas.STAGES):
                    raise ValueError()
                if label['stage'] != claim.get('stage','unspecified'):
                    new['stage'] = label['stage']
                new['kind'] = label['kind']
                if 'node' in label:
                    if not isinstance(label['node'],str) or label['node'] not in self.concepts:
                        raise ValueError()
                    new['node'] = label['node']
            if new != dict(claim, why=claim['why'].strip()):
                if any(new.get(field) != claim.get(field) for field in ('why', 'kind', 'node', 'quote')):
                    new.pop('branches', None)
                changed.add(key)
                editable[key] = dict(editable[key], claims=[new])
        kept = [editable.get(e['id'], e) for e in kept]
        if kept[-1]['type'] == 'insight':
            if changed.intersection(kept[-1]['refs']):
                raise ValueError()
            if not set(kept[-1]['refs']).issubset(selected):
                raise ValueError()
            edits = data.get('edits')
            if not isinstance(edits, dict) or any(not isinstance(edits.get(k), str) or
                                                   not edits[k].strip() for k in EDIT):
                raise ValueError()
            kept[-1] = dict(kept[-1], **{k: edits[k] for k in EDIT})
        kept = [{k:v for k,v in e.items() if k not in ("caption", "manual")} for e in kept]
        atlas.update(self.folder, kept)
        self.saved = True

    def run(self, data):
        action = data.get('action')
        with self.lock:
            if action == 'state':
                return self.state()
            if data.get('version') != self.version:
                return self.state('会话已变化，请核对当前内容。')
            if action == 'clear':
                if self.cancel is not None:
                    self.cancel.set()
                    self.cancel = None
                self.busy = False
                self.last_error = ''
                self.version += 1
                self.history, self.draft, self.saved = [], None, False
                self.notes.clear()
                self.traces.clear()
                self.originals.clear()
                self.failed = None
                self.map_trace = self.previous_trace = None
                self.scene = '对话 '+secrets.token_hex(8)
                return self.state()
            if self.busy or self.saved:
                return self.state('请等待请求结束或重新开始。')
            if action == 'save':
                self.save(data)
            elif action == 'note':
                if data.get('confirm') is not True:
                    raise ValueError()
                event = note.make(self.history, data.get('turn'), data.get('node'),
                                  data.get('kind'), data.get('quote'), data.get('why'),
                                  data.get('stage','unspecified'))
                event['claims'][0]['source'] = '本人选录'
                caption = self.concepts[data['node']][0]+' · '+atlas.KINDS[data['kind']]
                self.notes[data['turn']] = dict(event, scene=self.scene, manual=True,
                                                caption='本人选录 · '+caption)
            elif action == 'unselect':
                turn = data.get('turn')
                if type(turn) is not int or turn not in self.notes:
                    raise ValueError()
                del self.notes[turn]
            elif action == 'undo' and self.history:
                self.notes.pop(len(self.history)-1, None)
                del self.history[-2:]
                self.traces.pop()
                self.originals.pop()
                self.failed = None
                self.map_trace = self.previous_trace = None
                self.draft = None
            elif action in ('chat', 'draft', 'retry') and data.get('consent') is True:
                if self.local_only:
                    raise ValueError()
                if action == 'chat':
                    line = data.get('text')
                    if not isinstance(line, str) or not line.strip():
                        raise ValueError()
                    user = dict(role='user', content=line)
                    messages = (self.protocol.conversation([*self.history,user]) if self.protocol
                                else [self.system, *self.history, user])
                elif action == 'retry':
                    if not self.draft or not self.draft.get('syntax_error') or 'previous' in self.draft:
                        raise ValueError()
                    messages = self.draft['messages']
                elif self.history:
                    messages = (self.protocol or mapping).request(self.history)
                else:
                    raise ValueError()
                self.last_error = ''
                self.started = time.monotonic()
                self.busy = True
                self.cancel = cancel = threading.Event()
                version = self.version
            else:
                raise ValueError()
            if not self.busy:
                self.last_error = ''
                self.version += 1
                return self.state()

        partial = finish = None
        captured = []
        try:
            if self.call is generate:
                reply = self.call(messages, capture=captured.append, cancel=cancel)
            else:
                reply = self.call(messages)
        except IncompleteReply as error:
            partial,finish = error.content,error.finish
            reply = None
        except Exception:
            reply = None
        with self.lock:
            if version != self.version or self.cancel is not cancel:
                return self.state('已丢弃先前请求的结果。')
            self.busy = False
            self.cancel = None
            self.version += 1
            self.failed = None
            if reply is None:
                if captured:
                    self.failed = (captured[0],partial,finish)
                self.last_error = ('回复达到长度上限，未采用。' if finish=='length' else
                                   f"{MODEL} 未返回完整结果。请检查服务和密钥。未添加本次回复。")
                return self.state()
            if action == 'chat':
                try:
                    visible = self.protocol.publish(reply,[*self.history,user]) if self.protocol else reply
                except (ValueError, TypeError, AttributeError, RecursionError):
                    if captured:
                        self.failed = (captured[0],reply,'stop')
                    self.last_error = '主持回复无法读取，本轮没有加入对话。请核对后再试。'
                    return self.state()
                self.originals.append(reply)
                self.traces.append(captured[0] if captured else None)
                self.map_trace = self.previous_trace = None
                self.history.extend([user, dict(role='assistant', content=visible)])
                self.draft = None
            else:
                prefix = secrets.token_hex(8)
                nodes = atlas.graph()
                self.previous_trace = self.map_trace if action == 'retry' else None
                self.map_trace = captured[0] if captured else None
                previous = self.draft
                practice = previous.get('practice',False) if action=='retry' else data.get('practice') is True
                self.draft = dict(messages=messages, reply=reply, events=[], practice=practice)
                if action == 'retry':
                    self.draft['previous'] = previous['reply']
                try:
                    mapper = self.protocol or mapping
                    args = (self.history, normalize(reply), prefix, self.scene)
                    self.draft['events'] = (mapper.review_draft(*args,practice)
                                            if hasattr(mapper,'review_draft') else mapper.compile_draft(*args))
                    for event in self.draft["events"]:
                        if event["type"] == "turn":
                            claim = event["claims"][0]
                            event["caption"] = nodes[claim["node"]]["name"]+" · "+atlas.KINDS[claim["kind"]]
                        else:
                            event["caption"] = "思路与建议 · "+nodes[event["focus"]]["name"]
                except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
                    self.draft['events'] = []
                    self.draft['invalid'] = True
                    self.draft['syntax_error'] = isinstance(exc, json.JSONDecodeError)
            return self.state()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, body, mime='application/json', status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != '/' or self.headers.get('Host') != self.server.host:
            return self.respond(b'{}', status=404)
        self.respond((ROOT/'engine/chat.html').read_bytes().replace(b'{{MODEL}}',MODEL.encode()), 'text/html')

    def do_POST(self):
        s = self.server
        if (self.path != '/api' or self.headers.get('Host') != s.host or
                self.headers.get('Origin') != 'http://'+s.host or
                self.headers.get('Content-Type') != 'application/json' or
                not secrets.compare_digest(self.headers.get('X-Session', '').encode(), s.token.encode())):
            return self.respond(b'{}', status=403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1048576:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError()
            if data.get('action') == 'lab':
                from engine.lab import command
                line=data.get('line')
                if not isinstance(line,str) or len(line)>120:
                    raise ValueError()
                result=command(line)
                if not result:
                    raise ValueError()
                return self.respond(json.dumps(dict(result=result)).encode())
            if data.get('action') == 'library':
                # Only this explicit, authenticated request can read a saved profile.
                try:
                    result = records.manage(s.session.folder, data)
                except ValueError as exc:
                    result = dict(error=str(exc))
                if isinstance(result, bytes):
                    return self.respond(result, 'text/html')
                return self.respond(json.dumps(result).encode())
            if data.get('action') == 'download':
                with s.session.lock:
                    if not s.session.saved or data.get('version') != s.session.version:
                        raise ValueError()
                    page = (s.session.folder/'map.html').read_bytes()
                return self.respond(page, 'application/octet-stream')
            if data.get('action') == 'request_body':
                result = s.session.request_body(data)
            else:
                result = s.session.run(data)
        except (ValueError, TypeError, RecursionError):
            return self.respond(b'{}', status=400)
        except Exception:
            return self.respond(b'{}', status=500)
        self.respond(json.dumps(result).encode())


def server(session):
    s = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    s.session = session
    s.host = '127.0.0.1:'+str(s.server_port)
    s.token = secrets.token_hex(32)
    s.url = 'http://'+s.host+'/#'+s.token
    return s


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default='personal')
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('--local', action='store_true', help='仅查看与维护本机地图，不调用模型')
    args = parser.parse_args()
    if not args.profile or not all(c.isalnum() or c in '_-' for c in args.profile):
        parser.error('档案名仅限文字、数字、短横线和下划线')
    if not args.local and not os.environ.get('MIRROR_API_KEY'):
        parser.error('聊天前请设置环境变量 MIRROR_API_KEY。离线管理地图请加 --local')
    from engine import dialogue
    with server(Session(ROOT/'sessions'/'atlas'/args.profile, local_only=args.local, protocol=dialogue)) as app:
        print('本机私密链接，请勿分享。Ctrl+C 退出。', app.url, flush=True)
        if not args.no_open:
            webbrowser.open(app.url)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass

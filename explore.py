"""Opt-in local host with local, reviewed atlas updates."""
import argparse
from contextlib import closing
import json
import os
import secrets
import sqlite3
import sys
from calibration.mirror.client import complete
from calibration.mirror.model import MODEL
from engine import atlas, mapping, note, connections
from engine.draft_json import normalize

ROOT=atlas.ROOT


class IncompleteReply(ValueError):
    def __init__(self, content, finish):
        super().__init__('返回不完整，未采用。')
        self.content = content if isinstance(content,str) else None
        self.finish = finish if isinstance(finish,str) else None


def generate(messages, *, capture=None, cancel=None):
    body=dict(model=MODEL,messages=messages,temperature=.3,
              max_tokens=6144,chat_template_kwargs={'enable_thinking':True})
    payload=json.dumps(body,ensure_ascii=False).encode()
    if capture is not None:
        capture(payload)
    result=complete(payload,secrets.token_hex(32),cancel=cancel)
    choice=result['choices'][0]
    text=choice['message']['content']
    if choice.get('finish_reason')!='stop' or not isinstance(text,str) or not text.strip():
        raise IncompleteReply(text,choice.get('finish_reason'))
    return text


def review(events,ask,show):
    nodes=atlas.graph()
    kept=[]
    corrected=set()
    for e in events:
        if e['type']=='turn':
            c=e['claims'][0]
            status=' · '+atlas.STAGES[c['stage']] if 'stage' in c else ''
            show(f"\n{e['id']}　{nodes[c['node']]['name']} · {atlas.KINDS[c['kind']]}{status}\n"
                 f"前文　{e['prompt']}\n你的发言　{e['text']}\n引文　{c['quote']}\n待核对的解释　{c['why']}")
            action=ask('原话、概念、归属和解释都准确才输入 保留 ，输入 修改 可改解释，回车跳过。').strip()
            if action=='归属':
                kind,stage=note.classify(ask(note.PROMPT).strip(),c.get('stage','unspecified'))
                if kind!=c['kind'] or stage!=c.get('stage','unspecified'):
                    c=dict(c,kind=kind,stage=stage)
                    e=dict(e,claims=[c])
                    corrected.add(e['id'])
                show(atlas.KINDS[kind]+' · '+atlas.STAGES[stage])
                action='修改'
            if action=='修改':
                why=ask('这句话能说明什么？改动后依赖它的归纳和建议将跳过。回车放弃此条 > ').strip()
                if not why:
                    continue
                if why!=c['why'].strip():
                    e=dict(e,claims=[dict(c,why=why)])
                    corrected.add(e['id'])
                show('更正后的解释　'+why)
                action=ask('输入 保留 确认这条记录。').strip()
            if action=='保留':
                kept.append(e)
        elif set(e['refs']).issubset({t['id'] for t in kept}):
            if corrected.intersection(e['refs']):
                show('解释已更正，跳过依赖旧解释的归纳和建议。')
                continue
            show(f"依据　{'、'.join(e['refs'])}\n思路　{e['model']}\n边界　{e['boundary']}\n"
                 f"建议　{nodes[e['focus']]['name']} · {e['reason']}\n行动　{e['next']}\n观察　{e['test']}")
            action=ask('思路和建议都符合才输入 保留 ，输入 修改 可改文字，回车跳过。').strip()
            if action=='修改':
                for key,label in [('model','思路'),('boundary','边界'),('reason','理由'),('next','行动'),('test','观察')]:
                    e[key]=ask(label+'（回车保留原文） > ').strip() or e[key]
                    show(label+'　'+e[key])
                action=ask('输入 保留 纳入更正后的建议。').strip()
            if action=='保留':
                kept.append(e)
    return kept


def propose(history,folder,ask,show,call,protocol=None,practice=False):
    prefix=secrets.token_hex(8)
    mapper=protocol or mapping
    text=call(mapper.request(history))
    args=(history,normalize(text),prefix,'对话 '+prefix)
    events=mapper.review_draft(*args,practice) if hasattr(mapper,'review_draft') else mapper.compile_draft(*args)
    for event in events:
        for claim in event.get('claims',[]):
            claim.pop('branches',None)
    return confirm(events,folder,ask,show)


def confirm(events,folder,ask,show):
    if not events:
        show('本次没有可核对的依据，未写入。')
        return False
    show('草稿仅供核对。如果主意来自主持人，别把它记成独立解释。')
    kept=review(events,ask,show)
    if not kept:
        show('没有保留条目。')
        return False
    show(f'将保存到 {folder}。保留的发言会连同完整前文一轮、原话和归纳写入本机，旧图保留原话依据，旧建议失效。')
    if ask('输入 保存 写入并结束，其他输入取消。').strip()!='保存':
        return False
    atlas.update(folder,kept)
    show('地图已更新　'+str(folder/'map.html'))
    return True


def correct(folder,target,ask=input,show=print):
    path=folder/'history.sqlite'
    atlas.require(path.is_file(),'当前档案还没有地图。')
    with closing(sqlite3.connect(path,timeout=30)) as db:
        row=db.execute('SELECT data FROM events WHERE id=?',(target,)).fetchone()
    atlas.require(row,'原话编号不存在。')
    old=json.loads(row[0])
    atlas.require(old['type']=='turn','只能更正原话归属。')
    nodes=atlas.graph()
    show('你的发言　'+old['text'])
    changed=False
    for claim in old['claims']:
        show(nodes[claim['node']]['name']+' · '+atlas.KINDS[claim['kind']]+' · '+atlas.STAGES[claim.get('stage','unspecified')]+'　'+claim['quote']+'　'+claim['why'])
        action=ask(note.PROMPT+'回车原样保留。').strip()
        if not action:
            continue
        kind,stage=note.classify(action,claim.get('stage','unspecified'))
        why=ask('你的更正理由 > ').strip()
        atlas.require(why,'更正理由不能为空。')
        claim.update(kind=kind,stage=stage,why=why)
        claim.pop('alternative',None)
        claim.pop('probe',None)
        changed=True
    if changed and ask('将替换这条记录并移除旧归纳、关联的联系和预测。输入 更正 确认。').strip()=='更正':
        old['id']=secrets.token_hex(16)
        atlas.update(folder,[dict(type='withdraw',id=secrets.token_hex(16),target=target,reason='本人更正'),old])
        show('更正后的原话编号　'+old['id'])


def local(folder,withdraw,ask=input,show=print):
    atlas.require((folder/'history.sqlite').is_file(),'当前档案还没有地图。')
    model=atlas.update(folder,[])
    ids=set()
    for n in model['nodes']:
        for e in n['evidence']:
            ids.add(e['ref'])
            if not withdraw or withdraw==e['ref']:
                show(f"{e['ref']}　{n['name']} · {atlas.KINDS[e['kind']]} · {atlas.STAGES[e.get('stage','unspecified')]}　{e['quote']}　{e['why']}")
    if not withdraw:
        connections.describe(model,show)
    if withdraw:
        atlas.require(withdraw in ids,'没有这条有效记录。')
        if ask('输入 撤回 同时移除依赖这条原话的联系和预测，并清除当次归纳。数据库仍保留历史。').strip()=='撤回':
            atlas.update(folder,[dict(type='withdraw',target=withdraw,reason='本人撤回',id=secrets.token_hex(16))])
            show('已撤回。')
    show(str(folder/'map.html'))


def inspect_history(command,system,history,show,records=()):
    """View an existing message or reconstruct the exact chat input before a reply."""
    parts=command.split()
    if parts[0]=='/source':
        query=command[len('/source'):].strip()
        if not query:
            show('输入 /source 和一段要核对的原话。')
            return True
        hits=[(i,m) for i,m in enumerate(history,1) if query in m['content']]
        show(f'本轮有 {len(hits)} 条发言逐字匹配。首处用词不能证明观点归属，改写也可能漏掉。')
        for i,m in hits:
            show(f"{i}　{'你' if m['role']=='user' else '主持'}　{m['content']}")
        return True
    if parts[0] not in ('/quote','/context','/raw'):
        return False
    if len(parts)==1:
        if parts[0]=='/raw':
            show(records[-1][1] if records else '还没有主持回复。')
        elif parts[0]=='/context':
            show(json.dumps(records[-1][0] if records else [system],ensure_ascii=False,indent=2))
        elif not history:
            show('当前还没有发言。')
        else:
            for i,m in enumerate(history,1):
                show(str(i)+'　'+('你' if m['role']=='user' else '主持')+'　'+m['content'])
        return True
    if len(parts)!=2 or not parts[1].isascii() or not parts[1].isdigit() or len(parts[1])>9:
        show('请先用 /quote 查看编号。')
        return True
    index=int(parts[1])-1
    if not 0<=index<len(history):
        show('当前对话没有这个编号。')
    elif parts[0]=='/quote':
        show(history[index]['content'])
    elif history[index]['role']!='assistant':
        show('请选择主持回复的编号。')
    elif parts[0]=='/raw':
        show(records[index//2][1])
    else:
        show(json.dumps(records[index//2][0],ensure_ascii=False,indent=2))
    return True


def chat(folder,ask=input,show=print,call=generate,*,protocol=None):
    show(f'本轮聊天通过 HTTP 发往指定内网 {MODEL}，服务端留存未知。不要输入秘密。旧地图不会发送。'
         ' /map 会把本轮对话与概念目录交给同一服务起草地图，逐项确认后才在本机存档。'
         ' /lab 本地试算，不发送或存档。/practice 整理并附纸上练习。核对原话时可输入 归属 更正来源和检验状态。/source 关键词 查本轮措辞来源，/quote 查原话和编号，/undo 移除最近一轮，/clear 清空本轮历史，/context 查看上次主持的实际输入，/raw 查看原始回复，/failed 查看刚失败的主持请求，/stop 或空行退出。')
    if ask('同意才输入 同意 。').strip()!='同意':
        return
    system=dict(role='system',content=(ROOT/'SKILL.md').read_text(encoding='utf8')+
                '\n你没有文件工具。生成地图由用户在终端输入 /map 操作。请勿声称已经保存。')
    if protocol:
        system=protocol.host()
    history=[]
    records=[]
    failed=None
    while True:
        line=ask('你 > ' if history else '想聊什么？ > ').strip()
        if line in ('','/stop'):
            return
        if line=='/failed':
            show(json.dumps(failed,ensure_ascii=False,indent=2) if failed else '没有保留的失败请求。')
            continue
        if line in ('/undo','/clear'):
            failed=None
            if line=='/clear':
                history.clear()
                records.clear()
            else:
                del history[-2:]
                del records[-1:]
            show(f'当前还剩 {len(history)//2} 轮。已发送的消息无法从服务端撤回。')
            continue
        if inspect_history(line,system,history,show,records):
            continue
        if line=='/note':
            try:
                show('仅本地选录一条依据，不生成建议。保存时整条发言和相邻前文也会入档，旧建议会失效。')
                events=note.select(history,ask,show)
                if events and confirm(events,folder,ask,show):
                    return
            except ValueError as error:
                show(str(error))
            continue
        if line.split()[:1]==['/lab']:
            from engine.lab import command
            try:
                show(command(line))
            except ValueError as exc:
                show(str(exc))
            continue
        if line.startswith('/') and line not in ('/map','/practice'):
            show('可用命令 /map、/practice、/note、/source、/quote、/undo、/clear、/context、/raw、/stop。')
            continue
        try:
            if line in ('/map','/practice'):
                if history and propose(history,folder,ask,show,call,protocol,line=='/practice'):
                    return
                continue
            user=dict(role='user',content=line)
            messages=protocol.conversation([*history,user]) if protocol else [system,*history,user]
            failed=None
            raw=None
            try:
                raw=call(messages)
                reply=protocol.publish(raw,[*history,user]) if protocol else raw
            except (ValueError,TypeError,AttributeError,RecursionError,OSError,KeyError,IndexError) as error:
                failed=dict(messages=messages,reply=getattr(error,'content',raw),
                            finish=getattr(error,'finish',None),error=type(error).__name__,
                            status=getattr(error,'code',None))
                show('本轮未加入对话。用 /failed 核对本机输入与返回。')
                continue
            records.append((messages,raw))
            history.extend([user,dict(role='assistant',content=reply)])
            show(reply)
        except ValueError as error:
            show('未采用该回复。'+str(error)+' 可用 /note 只在本机选录原话。')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',default='personal')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--list',action='store_true')
    group.add_argument('--connect',action='store_true',help='离线对照两条原话，记录联系及边界')
    group.add_argument('--disconnect',metavar='ID',help='解除一条本人确认的联系')
    group.add_argument('--correct',metavar='ID')
    group.add_argument('--withdraw',metavar='ID')
    a=parser.parse_args()
    if not a.profile or not all(c.isalnum() or c in '_-' for c in a.profile):
        parser.error('非法档案名')
    directory=ROOT/'sessions'/'atlas'/a.profile
    try:
        if a.connect or a.disconnect:
            connections.edit(directory,a.disconnect)
        elif a.correct:
            correct(directory,a.correct)
        elif a.list or a.withdraw:
            local(directory,a.withdraw)
        elif not os.environ.get('MIRROR_API_KEY'):
            sys.exit('请先在本机设置 MIRROR_API_KEY。查看和撤回不需要密钥。')
        else:
            from engine import dialogue
            chat(directory,protocol=dialogue)
    except (EOFError,KeyboardInterrupt):
        pass
    except (ValueError,OSError,sqlite3.Error) as exc:
        sys.exit(str(exc))

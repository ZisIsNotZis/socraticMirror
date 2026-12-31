"""Evidence-backed personal knowledge atlas. Standard library, offline, no model calls."""
import argparse
import hashlib
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

if __package__:
    from .state import load_data
else:
    from state import load_data

ROOT = Path(__file__).resolve().parents[1]
AREAS = dict(llm_foundation='数学与学习基础', architecture='网络架构', pretraining='预训练与数据',
             posttraining_alignment='后训练与对齐', rl_reasoning='强化学习与推理', evaluation='模型评估',
             efficiency_serving='推理与部署', systems_infra='计算与系统', retrieval_search='检索与搜索',
             agent_harness='智能体与工具', multimodal_vision='多模态与视觉',
             generative_media='生成媒体', safety_redteam='安全与防护')
KINDS = dict(explain='独立解释', derive='现场推导', transfer='新情境运用', hint='得到提示',
             mention='只提到', limit='具体疑点')
LABELS = dict(unknown='未探索', touched='待验证', supported='有独立依据', applied='跨情境运用', check='待辨析')
POSITIVE = {'explain', 'derive', 'transfer'}


STAGES = dict(unspecified='未说明', guess='尚属猜想', reasoning='有理由的推断',
              plan='计划检验', observed='本人说已观察到')


def independent(claim):
    """Independent reasoning can support a plan without establishing its result."""
    return claim['kind'] in POSITIVE and claim.get('stage') != 'guess'


def graph():
    return {n['id']: {k:n[k] for k in ('id','name','aliases','cluster','requires')}
            for n in load_data(ROOT/'data/concepts.yaml')}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(obj, *keys):
    for key in keys:
        require(isinstance(obj.get(key), str) and obj[key].strip(), '缺少文字字段 '+key)


def build(nodes, events):
    active = {}
    insights = []
    connections = {}
    seen = set()
    withdrawn = {}
    for event in events:
        require(isinstance(event, dict), '需要 JSON 对象')
        fields(event,'id','type')
        eid = event['id']
        require(eid not in seen, '事件 ID 已用')
        seen.add(eid)
        if event['type'] == 'withdraw':
            fields(event,'target','reason')
            require(event['target'] in active, '只能撤回有效原话')
            withdrawn[event['target']] = {c['node'] for c in active[event['target']]['claims']}
            del active[event['target']]
            connections = {k:v for k,v in connections.items() if event['target'] not in v['refs']}
            # A following correction may replace this turn. Keep summaries
            # provisionally so precise claim dependencies can be migrated.
        elif event['type'] == 'turn':
            fields(event,'scene','prompt','text')
            items = event.get('claims')
            require(isinstance(items,list) and items, '请给出有依据的概念')
            tagged = set()
            for item in items:
                require(isinstance(item,dict), '概念记录必须是对象')
                fields(item,'node','kind','quote','why')
                node = item['node']
                require(node in nodes and node not in tagged, '概念未知或同轮重复 '+node)
                tagged.add(node)
                require(item['kind'] in KINDS, '未知依据类型')
                stage = item.get('stage', 'unspecified')
                require(isinstance(stage, str) and stage in STAGES, '未知检验状态')
                require(item['kind']!='transfer' or stage not in ('plan','guess'),
                        '仅有猜想或计划不能标为跨情境运用')
                require(item['quote'] in event['text'], '引文须逐字来自本轮用户')
                if item['kind'] == 'limit':
                    fields(item,'alternative','probe')
            replaces = event.get('replaces')
            if replaces is not None:
                fields(event, 'replaces', 'replaces_node')
                require(replaces not in active and replaces in withdrawn and
                        event['replaces_node'] in withdrawn[replaces],
                        '更正必须紧接一条已撤回的原话')
                del withdrawn[replaces]
                # Only a declared, claim-scoped source can survive correction.
                migrated=[]
                for summary in insights:
                    deps=summary.get('deps')
                    if not isinstance(deps,list) or not deps:
                        continue
                    if any(d.get('ref')==replaces and d.get('node')==event['replaces_node'] for d in deps):
                        continue
                    candidate=dict(summary)
                    candidate['refs']=[eid if r==replaces else r for r in summary['refs']]
                    candidate['deps']=[dict(d,ref=eid) if d.get('ref')==replaces else d for d in deps]
                    if all(d.get('ref') in active or d.get('ref')==eid for d in candidate['deps']) and \
                       all(any(c['node']==d.get('node') and (independent(c) or (c['kind']=='limit' and c.get('stage')!='guess'))
                               for c in (items if d.get('ref')==eid else active[d['ref']]['claims'])) for d in candidate['deps']):
                        migrated.append(candidate)
                insights=migrated
            else:
                insights=[]
            active[eid] = event
        elif event['type'] == 'connect':
            fields(event,'relation','boundary')
            anchors=event.get('anchors')
            require(isinstance(anchors,list) and len(anchors)==2,'需要两条原话')
            refs=[]
            for anchor in anchors:
                require(isinstance(anchor,dict),'需要原话编号和概念')
                fields(anchor,'ref','node')
                ref=anchor['ref']
                require(ref in active and ref not in refs,'需要两条不同的有效原话')
                require(any(c['node']==anchor['node'] and independent(c)
                            for c in active[ref]['claims']),'每端需要该概念的独立依据')
                refs.append(ref)
            require(active[refs[0]]['scene']!=active[refs[1]]['scene'],'请选择两个不同情境')
            pair={(a['ref'],a['node']) for a in anchors}
            require(not any(pair=={(a['ref'],a['node']) for a in v['anchors']}
                            for v in connections.values()),'这对依据已经连过，请先解除旧联系')
            connections[eid]=dict(id=eid,anchors=anchors,refs=refs,relation=event['relation'],
                                  boundary=event['boundary'])
        elif event['type'] == 'disconnect':
            fields(event,'target')
            require(event['target'] in connections,'只能解除当前有效的联系')
            del connections[event['target']]
        elif event['type'] == 'insight':
            fields(event,'model','boundary','next','test','reason')
            refs = event.get('refs')
            require(isinstance(refs,list) and refs and all(r in active for r in refs), '归纳引用失效')
            deps=event.get('deps')
            require(deps is None or (isinstance(deps,list) and deps and all(isinstance(d,dict) and set(d)=={'ref','node'} and
                    d['ref'] in refs and any(c['node']==d['node'] and (independent(c) or (c['kind']=='limit' and c.get('stage')!='guess'))
                                             for c in active[d['ref']]['claims']) for d in deps)),
                    '归纳必须列出有效的原话与概念依据')
            require(event.get('focus') in nodes, '学习目标不在图中')
            require(any(independent(c) or (c['kind']=='limit' and c.get('stage')!='guess')
                        for r in refs for c in active[r]['claims']),
                    '仅有附和、提及、提示或猜想不足以归纳思路')
            insights.append(event)
        elif event['type'] == 'dismiss':
            fields(event,'target')
            require(any(s['id']==event['target'] for s in insights),'只能撤回当前有效的归纳')
            insights=[s for s in insights if s['id']!=event['target']]
        else:
            raise ValueError('未知事件类型')

    by_node = defaultdict(list)
    for eid, event in active.items():
        for claim in event['claims']:
            by_node[claim['node']].append(dict(claim, ref=eid, scene=event['scene'], prompt=event['prompt'],
                                               independent=independent(claim)))
    result = []
    for node in nodes.values():
        entries = by_node[node['id']]
        scenes = set()
        applied = False
        for e in entries:
            if e['kind']=='transfer' and scenes - {e['scene']}:
                applied = True
            if e['independent']:
                scenes.add(e['scene'])
        status = ('check' if any(e['kind']=='limit' for e in entries) else
                  'applied' if applied else 'supported' if scenes else
                  'touched' if entries else 'unknown')
        result.append(dict(node, status=status, evidence=entries))
    insights=[s for s in insights if (s.get('deps') and all(d.get('ref') in active and
              any(c['node']==d.get('node') and (independent(c) or (c['kind']=='limit' and c.get('stage')!='guess'))
                  for c in active[d['ref']]['claims']) for d in s['deps'])) or
              ('deps' not in s and all(r in active for r in s['refs']))]
    return dict(areas=AREAS, labels=LABELS, kinds=KINDS, stages=STAGES, nodes=result, insights=insights,connections=list(connections.values()),
                counts=Counter(n['status'] for n in result), turns=len(active))


def html(model, title='我的大模型知识地图'):
    template = (ROOT/'engine/atlas.html').read_text(encoding='utf8')
    payload = json.dumps(dict(model,title=title),ensure_ascii=False).replace('<',r'\u003c')
    return template.replace('/*ATLAS*/',payload)


def render(model, path, title):
    page = html(model, title)
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as tmp:
        tmp.write(page)
    os.replace(tmp.name, path)


def revision(events):
    return hashlib.sha256(json.dumps(list(events),ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def update(folder, batch, *, expected=None):
    nodes = graph()
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder/'history.sqlite', timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, data TEXT, created TEXT)')
        db.execute('BEGIN IMMEDIATE')
        existing = {key:json.loads(raw) for key,raw in db.execute('SELECT id,data FROM events ORDER BY rowid')}
        if expected is not None:
            require(revision(existing.values()) == expected, '另一处已更新地图，请重新打开核对。')
        for event in batch:
            require(isinstance(event,dict),'每条事件须为对象')
            fields(event,'id')
            key = event['id']
            if key in existing:
                require(existing[key] == event, '同一 ID 不得更改内容')
                continue
            existing[key] = event
            db.execute('INSERT INTO events VALUES (?,?,?)',
                       (key,json.dumps(event,ensure_ascii=False),datetime.now(timezone.utc).isoformat()))
        model = build(nodes,existing.values())
        db.commit()
        # Serialize publishing too, so an older snapshot cannot replace a newer one.
        db.execute('BEGIN IMMEDIATE')
        model = build(nodes,[json.loads(r[0]) for r in db.execute('SELECT data FROM events ORDER BY rowid')])
        render(model, folder/'map.html','我的大模型知识地图')
    return model


def example_events():
    return [*json.loads((ROOT/'data/atlas_example.json').read_text(encoding='utf8')),
            json.loads((ROOT/'data/atlas_connection.json').read_text(encoding='utf8'))]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['find','record','show','demo','blank'])
    parser.add_argument('query',nargs='?')
    parser.add_argument('--profile',default='personal')
    args=parser.parse_args()
    if args.action=='find':
        for n in graph().values():
            if (args.query or '').lower() in ' '.join([n['id'],n['name'],n['cluster'],AREAS[n['cluster']],*n['aliases']]).lower():
                print(n['id'],n['name'],AREAS[n['cluster']])
        return
    if args.action in ('demo','blank'):
        demo=args.action=='demo'
        events=example_events() if demo else []
        render(build(graph(),events),ROOT/('example-map.html' if demo else 'knowledge-map.html'),
               '示例地图 · 虚构回答' if demo else '大模型知识地图 · 空白底图')
        return
    require(args.profile and all(c.isalnum() or c in '_-' for c in args.profile),'非法档案名')
    folder=ROOT/'sessions'/'atlas'/args.profile
    batch=[]
    if args.action=='record':
        batch=json.loads(Path(args.query).read_text(encoding='utf8') if args.query else sys.stdin.read())
        require(isinstance(batch,list) and batch,'提交非空事件数组')
    model=update(folder,batch)
    print(folder/'map.html')
    print(json.dumps({'counts':model['counts'],'insights':model['insights'],'connections':model['connections'],
                      'evidence':{n['id']:n['evidence'] for n in model['nodes'] if n['evidence']}},ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))

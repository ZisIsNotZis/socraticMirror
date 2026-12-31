"""Explicit, local-only review. Never mix saved profile material into chat state."""
from contextlib import closing
import json
import secrets
import sqlite3
from . import atlas, note

INSIGHT_FIELDS = ('model', 'boundary', 'reason', 'next', 'test')


def snapshot(folder):
    """Read one consistent revision, without creating or republishing an empty archive."""
    path=folder/'history.sqlite'
    events=[]
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as db:
            events=[json.loads(x) for x, in db.execute('SELECT data FROM events ORDER BY rowid')]
    model=atlas.build(atlas.graph(),events)
    active={e['ref'] for n in model['nodes'] for e in n['evidence']}
    turns={e['id']:e for e in events if e['id'] in active}
    return atlas.revision(events),turns,model


def view(revision,turns,model):
    rows=[]
    for t in reversed(list(turns.values())):
        claims=[dict(c,independent=atlas.independent(c)) for c in t['claims']]
        rows.append(dict(id=t['id'],text=t['text'],prompt=t['prompt'],scene=t['scene'],claims=claims))
    return dict(revision=revision,turns=rows,connections=model['connections'],insights=model['insights'])


def new_id():
    return secrets.token_hex(16)


def edit_claim(turn,data):
    """Use the stored turn and keep sibling claims, provenance and the scene intact."""
    index=data.get('index')
    claims=turn['claims'][:]
    atlas.require(type(index) is int and 0<=index<len(claims),'请选择有效的原话。')
    old=claims[index]
    fields=('kind','stage','node','quote','why')
    atlas.fields(data,*fields)
    new={k:data[k] for k in fields}
    new['why']=new['why'].strip()
    atlas.require(new['quote'] in turn['text'],'请从原发言中截取连续原话。')
    atlas.require(new['kind'] in note.KINDS.values() or new['kind']==old['kind'],'无法识别依据类型。')
    atlas.require(new['stage'] in atlas.STAGES,'无法识别检验状态。')
    atlas.require(new['node'] in atlas.graph(),'请选择有效概念。')
    atlas.require(all(i==index or c['node']!=new['node'] for i,c in enumerate(claims)),
                  '同一发言已经记录了这个概念。')
    if new['kind']=='limit':
        atlas.require(new['node']==old['node'] and new['quote']==old['quote'],
                      '更换疑点的原话或概念时，请重新指定依据类型。')
    atlas.require(any(v!=old.get(k,'unspecified' if k=='stage' else None) for k,v in new.items()),
                  '这条记录没有变化。')
    revised=dict(old,**new)
    if any(new[key] != old.get(key) for key in ('kind','node','quote','why')):
        revised.pop('branches',None)
    if new['kind']!='limit':
        revised.pop('alternative',None)
        revised.pop('probe',None)
    claims[index]=revised
    return dict(turn,id=new_id(),claims=claims,replaces=turn['id'],replaces_node=old['node'])


def manage(folder,data):
    rev,turns,model=snapshot(folder)
    op=data.get('operation')
    if op=='open':
        return view(rev,turns,model)
    atlas.require(data.get('revision')==rev,'另一处已更新地图，请重新打开核对。')
    if op=='download':
        return atlas.html(model).encode('utf8')
    atlas.require(data.get('confirm') is True,'请确认本次修改。')
    target=data.get('target')
    batch=[]
    if op in ('correct','withdraw'):
        atlas.require(isinstance(target,str) and target in turns,'原话已失效，请重新打开核对。')
        batch=[dict(type='withdraw',id=new_id(),target=target,
                    reason='本人更正' if op=='correct' else '本人撤回')]
        if op=='correct':
            batch.append(edit_claim(turns[target],data))
    elif op=='connect':
        anchors=data.get('anchors')
        atlas.fields(data,'relation','boundary')
        atlas.require(isinstance(anchors,list) and len(anchors)==2 and
                      all(isinstance(a,dict) and set(a)=={'node','ref'} for a in anchors),
                      '请选两条不同情境的原话。')
        batch=[dict(id=new_id(),type=op,anchors=anchors,relation=data['relation'].strip(),
                    boundary=data['boundary'].strip())]
    elif op=='disconnect':
        batch=[dict(id=new_id(),type=op,target=target)]
    elif op in ('dismiss','revise'):
        old=next((s for s in model['insights'] if s['id']==target),None)
        atlas.require(old,'归纳已失效，请重新打开核对。')
        batch=[dict(id=new_id(),type='dismiss',target=target)]
        if op=='revise':
            atlas.fields(data,*INSIGHT_FIELDS)
            changes={k:data[k].strip() for k in INSIGHT_FIELDS}
            atlas.require(any(changes[k]!=old[k] for k in changes),'这条归纳没有变化。')
            batch.append(dict(old,id=new_id(),**changes))
    else:
        raise ValueError('无法识别地图操作。')
    atlas.require(turns,'目前还没有已保存的记录。')
    atlas.update(folder,batch,expected=rev)
    return view(*snapshot(folder))

"""Local comparisons between two independent pieces of evidence."""
import secrets
from . import atlas


def available(model):
    return [(n,e) for n in model['nodes'] for e in n['evidence'] if atlas.independent(e)]


def describe(model,show):
    names={n['id']:n['name'] for n in model['nodes']}
    for item in model['connections']:
        pair=' ↔ '.join(names[a['node']]+'（'+a['ref']+'）' for a in item['anchors'])
        show(f"联系 {item['id']}　{pair}\n{item['relation']}\n适用边界　{item['boundary']}")


def edit(folder,remove=None,ask=input,show=print):
    atlas.require((folder/'history.sqlite').is_file(),'没有可供对照的个人地图。')
    model=atlas.update(folder,[])
    describe(model,show)
    if remove:
        atlas.require(any(v['id']==remove for v in model['connections']),'无效的联系编号。')
        if ask('只删除这条联系，保留两条原话。输入 解除 确认。').strip()=='解除':
            atlas.update(folder,[dict(id=secrets.token_hex(12),type='disconnect',target=remove)])
            show('已解除　'+str(folder/'map.html'))
        return
    choices=available(model)
    if len({e['scene'] for n,e in choices})<2:
        show('目前没有两个不同情境的独立依据。猜想、提示、复述与单纯提及不计入。')
        return
    show('只在本机对照。选两次不同处境的独立发言，重复同一题请跳过。回车取消。')
    for i,(n,e) in enumerate(choices,1):
        show(f"{i}　{n['name']} · {e['scene']}\n　{e['quote']}")
    numbers=ask('输入两个序号，用空格分开 > ').split()
    if not numbers:
        return
    atlas.require(len(numbers)==2 and all(s.isdecimal() and 1<=int(s)<=len(choices) for s in numbers),
                  '请用两个有效序号。')
    pair=[choices[int(s)-1] for s in numbers]
    atlas.require(pair[0][1]['scene']!=pair[1][1]['scene'],'需要来自不同情境的发言。')
    for n,e in pair:
        show(f"{n['name']}　{e['prompt']}\n你的话　{e['quote']}\n当时的归纳　{e['why']}")
    reason=ask('两次判断用了什么共同理由，或者哪一点改变了？ > ').strip()
    if not reason:
        return
    limit=ask('换个条件，什么时候这个联系可能不成立？ > ').strip()
    if not limit:
        return
    item=dict(type='connect',id=secrets.token_hex(12),relation=reason,boundary=limit,
              anchors=[dict(ref=e['ref'],node=n['id']) for n,e in pair])
    show(reason+'\n适用边界　'+limit)
    if ask('确认这两个情境确实不同，输入 连接 保存。').strip()=='连接':
        atlas.update(folder,[item])
        show('已保存联系 '+item['id']+'　'+str(folder/'map.html'))

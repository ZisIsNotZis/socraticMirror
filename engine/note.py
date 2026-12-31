"""Local, explicit recovery for a user-selected line. No API access."""
import secrets
from . import atlas


KINDS={'1':'hint','2':'mention','3':'derive','4':'explain'}
STAGES={'猜想':'guess','推断':'reasoning','计划':'plan','观察':'observed','未明':'unspecified'}
PROMPT='1 得到提示　2 只提到　3 现场推导　4 独立解释。可在编号后加 猜想 / 推断 / 计划 / 观察 / 未明，如 3 计划。'


def classify(choice, stage='unspecified'):
    parts=choice.split()
    atlas.require(1<=len(parts)<=2 and parts[0] in KINDS and
                  (len(parts)==1 or parts[1] in STAGES),'无法识别依据类型或检验状态。')
    return KINDS[parts[0]], STAGES[parts[1]] if len(parts)>1 else stage


def select(history,ask,show):
    candidates={str(i):m['content'] for i,m in enumerate(history,1) if m['role']=='user'}
    if not candidates:
        return []
    for number,text in candidates.items():
        show(number+'　'+text)
    number=ask('只选本人仍认可的一条发言编号，回车取消。').strip()
    if not number:
        return []
    atlas.require(number in candidates,'只能选自己的发言编号。')
    text=candidates[number]
    quote=ask('要保留的连续原话（回车取整条） > ').strip() or text
    atlas.require(quote in text,'引文须逐字来自这条发言。')
    nodes=atlas.graph()
    while True:
        q=ask('搜索相关概念（中文或英文，回车取消） > ').strip().casefold()
        if not q:
            return []
        hits=[n for n in nodes.values() if q in ' '.join([n['id'],n['name'],*n['aliases']]).casefold()]
        if not hits:
            show('没找到，换个关键词试试。')
            continue
        for n in hits:
            show(n['id']+'　'+n['name'])
        node=ask('输入概念 ID，回车重新搜索。').strip()
        if node in {n['id'] for n in hits}:
            break
    choice=ask(PROMPT+'回车取消。').strip()
    if not choice:
        return []
    kind,stage=classify(choice)
    why=ask('当时怎么想的？若是检验计划，请说明是否已执行。回车取消。').strip()
    if not why:
        return []
    return [make(history,int(number),node,kind,quote,why,stage)]


def make(history,number,node,kind,quote,why,stage='unspecified'):
    atlas.require(type(number) is int and 1<=number<=len(history),'无效发言编号。')
    idx=number-1
    atlas.require(history[idx]['role']=='user','只能选自己的发言编号。')
    text=history[idx]['content']
    atlas.require(isinstance(quote,str) and quote.strip() and quote in text,'引文须逐字来自这条发言。')
    atlas.require(isinstance(node,str) and node in atlas.graph(),'未知概念。')
    atlas.require(kind in ('hint','mention','derive','explain'),'无法识别依据类型。')
    atlas.require(isinstance(stage,str) and stage in atlas.STAGES,'未知检验状态。')
    atlas.require(isinstance(why,str) and why.strip(),'请说明记录理由。')
    prompt=history[idx-1]['content'] if idx and history[idx-1]['role']=='assistant' else '用户主动提出'
    key=secrets.token_hex(8)
    return dict(id=key+'-'+str(number),type='turn',prompt=prompt,text=text,scene='本人选录 '+key,
                 claims=[dict(node=node,kind=kind,quote=quote,why=why,stage=stage)])

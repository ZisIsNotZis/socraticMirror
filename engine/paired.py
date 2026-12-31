"""Frozen question-only priors, local adjustment and exact within-person comparisons."""
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from statistics import mean
import json

ROOT=Path(__file__).resolve().parents[1]
METHOD='qwen-question-odds-v1'


def lookup(tasks):
    priors=json.loads((ROOT/'data/transfer_priors.json').read_text(encoding='utf8'))
    keys=[sha256(json.dumps([q,observable],ensure_ascii=False).encode()).hexdigest()
          for q,observable,_ in tasks]
    if set(keys)!=set(priors) or len(keys)!=len(priors) or any(
            type(p) not in (int,float) or not 0<=p<=1 for p in priors.values()):
        raise ValueError('题面或观察标准与冻结的无图对照不匹配。')
    return [priors[k] for k in keys]


def adjust(p):
    return 7*p/(3+4*p)


def sensitivity(differences):
    """Drop one scored item at a time, retaining unchanged forecasts in the denominator."""
    if len(differences)<2:
        return []
    return [dict(omitted=i,gain=mean(d for j,d in differences if j!=i))
            for i,_ in differences]


def caution(rows,changed):
    if not changed:
        return '两种预测逐题相同，无法检验哪种更准。'
    if changed==1:
        return '全部差异来自一道题，不能说明其他题也有相同效果。'
    values=[r['gain'] for r in rows]
    if min(values)<-1e-12 and max(values)>1e-12:
        return '去掉不同的单题，优劣会反转。'
    if min(map(abs,values))<1e-12:
        return '去掉一道题就可能打平。'
    return '逐一去掉一道题，改善方向不变。'


def evaluate(rows):
    if not rows:
        return dict(scored=0,adjusted=0,improvement=None,matching=None,pairs=[])
    pairs=[]
    for i,p,q,y in rows:
        if q not in (p,adjust(p)) or y not in (0,1):
            raise ValueError('预测或结局与已登记的规则不符。')
        pairs.append(dict(question=i,without_map=p,with_map=q,observed=y,
                          improvement=(p-y)**2-(q-y)**2))
    n=len(rows)
    k=sum(p!=q for _,p,q,y in rows)
    gain=mean(v['improvement'] for v in pairs)
    matching=None
    if 0<k<n:
        possible=[(p-y)**2-(adjust(p)-y)**2 for _,p,q,y in rows]
        gains=[sum(assignment)/n for assignment in combinations(possible,k)]
        matching=dict(assignments=len(gains),mean_random_gain=mean(gains),
                      excess=gain-mean(gains),
                      as_good_or_better=sum(g>=gain-1e-12 for g in gains))
    return dict(scored=n,adjusted=k,improvement=gain,matching=matching,pairs=pairs,
                leave_one_out=sensitivity([(r['question'],r['improvement']) for r in pairs]),
                mean_brier=dict(without_map=mean((p-y)**2 for _,p,q,y in rows),
                                with_map=mean((q-y)**2 for _,p,q,y in rows)))


def summarize(events,eligible,key,n):
    b=[events[key('b',i)] for i in range(n)]
    f=[events[key('f',i)] for i in range(n)]
    if not any('question_prior' in v for v in b):
        return None
    groups={}
    for i,(base,personal) in enumerate(zip(b,f)):
        if base.get('method')!=METHOD or 'question_prior' not in base or 'question_adjusted' not in personal:
            raise ValueError('缺少事前登记的逐题预测，不能事后补填。')
        if base['id'] not in eligible:
            continue
        o=events[key('o',i)]
        groups.setdefault(o['reviewer'],[]).append((i+1,base['question_prior'],
                                                    personal['question_adjusted'],int(o['label']=='yes')))
    return dict(method=METHOD,by_reviewer={k:evaluate(v) for k,v in groups.items()})


def describe(result):
    lines=[f"已计分 {result['scored']} 题，未判 {result['unclear']} 题，撤回 {result['withdrawn']} 题。"]
    control=result.get('question_control')
    if control is None:
        lines.append('旧版登记只有固定对照，不补做逐题预测。')
    elif not control['by_reviewer']:
        lines.append('没有可以比较的独立作答。')
    else:
        for label,group in control['by_reviewer'].items():
            k=group['adjusted']
            lines.append(f"\n{label} · {group['scored']} 题中，个人依据改变了 {k} 题的预测。")
            for p in group['pairs']:
                outcome='出现' if p['observed'] else '未出现'
                lines.append(f"第 {p['question']} 题　行为{outcome}　无图 {p['without_map']:.0%} → 看图 {p['with_map']:.0%}　误差改善 {p['improvement']:+.3f}")
            lines.append(f"相对逐题对照，平均平方误差改善 {group['improvement']:+.4f}。正数表示这次看图更准。")
            lines.append(caution(group['leave_one_out'],k))
            match=group['matching']
            if not k:
                continue
            if match is None:
                lines.append('没有可互换的题目组合，无法判断把概率提高在这些题上是否更好。')
            else:
                lines.append(f"保持调整的题数相同，共有 {match['assignments']} 种分配（含当前分配），其中 {match['as_good_or_better']} 种至少一样准。")
    lines.append('\n五题只供个人回看。一次正向结果可能来自偶然。行为未出现不代表不会，概率也不表示掌握程度。')
    return '\n'.join(lines)

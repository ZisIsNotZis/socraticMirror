"""Voluntary local transfer check. Nothing in this module calls a model."""
import argparse
from contextlib import closing
from functools import wraps
import json
from secrets import SystemRandom
import sqlite3
import sys
if __package__:
    from . import forecast, paired, atlas
else:
    import forecast, paired, atlas

# Explicitly versioned. Never change questions after eliciting answers.
TASKS=(
    ('换了邮件助手后，每小时能处理的邮件翻倍了。团队准备向每位客户承诺更快收到第一封回复。你会怎么回应？',
     '主动区分单位时间处理量与单个客户的等待，或提出测量实际首封回复耗时。',
     ('latency','throughput','prefill_decode')),
    ('助手写的展览介绍称这幅画首次在海外展出，还附了博物馆页面。你会怎样决定这句话能不能印在海报上？',
     '主动核对所引原文是否支持“首次”或查一手资料核实该断言，仅说有出处或再问一次不算。',
     ('citation_grounding','retrieval_evaluation','retrieval_augmented_generation')),
    ('有人训练了一个乐谱识别助手，在网上流传多年的一套曲谱练习中拿了高分。你觉得能拿去处理新投稿吗？',
     '主动提到模型可能见过评测材料、训练与测试重叠，或提出用明确未见的材料验证。',
     ('pretraining_contamination','train_test_split','data_deduplication')),
    ('助手提交了活动报名，页面一直转圈，最后说请求超时。你现在会让它做什么？',
     '主动核实上次操作是否生效或防止重复报名。只说重试或找人处理不算。',
     ('tool_error_recovery','agent_tool_use','tool_guardrail')),
    ('一款工厂质检助手在一万张照片上判对了九千九百张。负责人问能不能上线拦截瑕疵品。你想告诉他什么？',
     '主动提到瑕疵占比、漏检、误拦中的任一项或要求查看分类别结果，单说准确率不够不算。',
     ('precision_recall','offline_evaluation','benchmarking')),
)

NARROW='single-concept-v1'
ANCHORS=('latency','citation_grounding','pretraining_contamination','tool_error_recovery','precision_recall')
PREFIX='local-transfer-v1-'
def key(tag,i):
    return PREFIX+tag+str(i)

def ledger(folder):
    path=folder/'history.sqlite'
    forecast.check(path.is_file(),'请先有个人地图。')
    with closing(sqlite3.connect(path,timeout=30)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='forecasts'").fetchone():
            return {}
        return {k:json.loads(raw) for k,raw in db.execute('SELECT id,data FROM forecasts ORDER BY rowid')}

def store(folder,i,phase,data=None):
    with closing(sqlite3.connect(folder/'history.sqlite',timeout=30)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS prospect(id TEXT PRIMARY KEY,data TEXT)')
        entry=key(phase,i)
        if data is not None:
            db.execute('INSERT INTO prospect VALUES (?,?)',(entry,forecast.canonical(data)))
            return data
        row=db.execute('SELECT data FROM prospect WHERE id=?',(entry,)).fetchone()
        return json.loads(row[0]) if row else None

def _order_record(sequence,method):
    return dict(method=method,sequence=[dict(position=n+1,question=i+1)
                                        for n,i in enumerate(sequence)])

def question_order(folder):
    """Return original zero-based task indices in their persisted presentation order."""
    record=store(folder,0,'order')
    if record is None:
        return list(range(len(TASKS)))
    rows=record.get('sequence') if isinstance(record,dict) else None
    forecast.check(isinstance(record,dict) and
                   record.get('method') in ('system-random-v1','legacy-fixed-v1') and
                   isinstance(rows,list) and len(rows)==len(TASKS), '题序记录不完整。')
    indices=[]
    for position,row in enumerate(rows,1):
        forecast.check(isinstance(row,dict) and row.get('position')==position and
                       type(row.get('question')) is int and 1<=row['question']<=len(TASKS),
                       '题序记录与题库不符。')
        indices.append(row['question']-1)
    forecast.check(sorted(indices)==list(range(len(TASKS))), '题序记录重复或缺题。')
    return indices

def lock_question_order(folder,randomize):
    """Persist one display order, never replacing an existing order or evidence."""
    record=store(folder,0,'order')
    if record is not None:
        return question_order(folder)  # Fail closed if a saved order was damaged.
    sequence=list(range(len(TASKS)))
    method='legacy-fixed-v1'
    if randomize:
        SystemRandom().shuffle(sequence)
        method='system-random-v1'
    record=_order_record(sequence,method)
    # INSERT is intentionally one-shot: concurrent or resumed runs cannot redraw.
    with closing(sqlite3.connect(folder/'history.sqlite',timeout=30)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS prospect(id TEXT PRIMARY KEY,data TEXT)')
        db.execute('INSERT OR IGNORE INTO prospect VALUES (?,?)',
                   (key('order',0),forecast.canonical(record)))
    return question_order(folder)

def prepare(folder):
    prior=ledger(folder)
    if not prior.get(key('f',len(TASKS)-1)):
        # A partially registered older trial must also remain on its original protocol.
        legacy=key('b',0) in prior and 'question_prior' not in prior[key('b',0)]
        probabilities=None if legacy else paired.lookup(TASKS)
        first=prior.get(key('b',0))
        narrow=first is None or first.get('scope_method')==NARROW
        if narrow:
            forecast.check(tuple(t[2][0] for t in TASKS)==ANCHORS,'单概念预测锚点已变化。')
        for i,(prompt,observable,_) in enumerate(TASKS):
            extra={} if legacy else dict(question_prior=probabilities[i],method=paired.METHOD)
            if narrow:
                extra.update(scope_method=NARROW,anchor=ANCHORS[i])
            forecast.update(folder,dict(type='baseline',id=key('b',i),prompt=prompt,observable=observable,
                                        without_map=.5,source='fixed',**extra))
        plan=store(folder,0,'plan')
        if plan is None:
            with closing(sqlite3.connect(folder/'history.sqlite')) as db:
                turns,seen=forecast.map_history(db)
            forecast.check(turns,'当前没有有效地图原话。')
            limits={c['node'] for t in turns.values() for c in t['claims'] if c['kind']=='limit'}
            plan=[]
            for i,(_,_,nodes) in enumerate(TASKS):
                refs=[r for r,t in turns.items() if any(c['node'] in nodes and c['node'] not in limits
                      and atlas.independent(c) for c in t['claims'])]
                plan.append(dict(refs=refs or list(turns),with_map=.7 if refs else .5,
                                 reason='有相关独立依据' if refs else '快照中未见可用独立依据，保留原概率'))
                if not legacy:
                    p=probabilities[i]
                    plan[-1]['question_adjusted']=paired.adjust(p) if refs else p
                    if narrow:
                        hits=[r for r in refs if any(c['node']==ANCHORS[i] and c['node'] not in limits
                              and atlas.independent(c) for c in turns[r]['claims'])]
                        plan[-1].update(narrow_refs=hits,narrow_adjusted=paired.adjust(p) if hits else p)
            store(folder,0,'plan',plan)
        for i,p in enumerate(plan):
            forecast.update(folder,dict(type='forecast',id=key('f',i),target=key('b',i),**p))
    prior=ledger(folder)
    for i,(prompt,observable,_) in enumerate(TASKS):
        b=prior[key('b',i)]
        forecast.check((b['prompt'],b['observable'])==(prompt,observable),'题库与已锁定版本不同。')

def exclusive_interview(fn):
    """Use a separate SQLite writer lock so answers can still commit one at a time."""
    @wraps(fn)
    def guarded(folder,*args,**kwargs):
        forecast.check((folder/'history.sqlite').is_file(),'请先有个人地图。')
        with closing(sqlite3.connect(folder/'prospect-lock.sqlite',timeout=0)) as guard:
            try:
                guard.execute('BEGIN IMMEDIATE')
            except sqlite3.OperationalError as exc:
                if getattr(exc,'sqlite_errorcode',None)==5 or 'database is locked' in str(exc):
                    raise ValueError('此档案正在另一窗口作答或标注，请回到原窗口继续。') from exc
                raise
            return fn(folder,*args,**kwargs)
    return guarded


def reserve_question(folder,i):
    """Check exposure and live references in the same commit that reserves a reveal."""
    with closing(sqlite3.connect(folder/'history.sqlite',timeout=30)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        turns,seen=forecast.map_history(db)
        events={k:json.loads(raw) for k,raw in db.execute('SELECT id,data FROM forecasts')}
        baseline=events[key('b',i)]
        prediction=events[key('f',i)]
        removed={e['target'] for e in events.values() if e['type']=='withdraw'}
        reason=None
        if baseline['prompt'].strip() in seen:
            reason='锁定后题面已在地图中出现'
        elif (baseline['id'] in removed or prediction['id'] in removed or
              any(ref not in turns for ref in prediction['refs'])):
            reason='锁定后预测或依据已失效'
        if reason:
            phase,record='answer',dict(skip=reason)
        else:
            phase,record='shown',dict(shown=True)
        db.execute('INSERT INTO prospect VALUES (?,?)',(key(phase,i),forecast.canonical(record)))
        return reason


@exclusive_interview
def collect(folder,ask=input,show=print):
    show('五道短题，随时可停。题面、预测、你的回答与后续标注只保存到本地个人档案，不上传。'
         '若见过题、得到提示或不想答，用 /skip。/stop 结束，已展示的题不能重答。')
    if ask('自愿参加才输入 同意 。').strip()!='同意':
        return
    before=ledger(folder)
    # Any prior registration means this is a resume or an old protocol. Preserve
    # its original question order, including trials interrupted mid-registration.
    had_protocol=(any(k.startswith(PREFIX) and e['type'] in ('baseline','forecast')
                      for k,e in before.items()) or
                  any(store(folder,i,phase) is not None for i in range(len(TASKS))
                      for phase in ('shown','answer')))
    prepare(folder)
    order=lock_question_order(folder,randomize=not had_protocol)
    scope_report(ledger(folder),set())
    for position,i in enumerate(order,1):
        prompt=TASKS[i][0]
        if store(folder,i,'answer'):
            continue
        if store(folder,i,'shown'):
            store(folder,i,'answer',dict(skip='上次展示后中断'))
            continue
        reason=reserve_question(folder,i)
        if reason:
            show(f'第 {position} 题已跳过，{reason}。')
            continue
        text=ask(f'\n{position}/{len(TASKS)}　原题 {i+1}/{len(TASKS)}　{prompt}\n> ').strip()
        skip=not text or text in ('/skip','/stop')
        store(folder,i,'answer',dict(skip='跳过或停止') if skip else dict(text=text))
        if text=='/stop':
            return
    show('作答已封存。可另行运行 mark 复核，暂不显示预测。')

def answers(folder):
    events=ledger(folder)
    forecast.check(key('f',len(TASKS)-1) in events,'尚未完成预测登记。')
    rows=[store(folder,i,'answer') for i in range(len(TASKS))]
    forecast.check(all(rows),'尚有题目未完成，请先用 ask 继续或跳过。')
    return rows

def resolved(events,i):
    """A cancelled forecast cannot receive an outcome, even an unclear one."""
    return key('o',i) in events or any(
        e['type']=='withdraw' and e['target'] in (key('b',i),key('f',i))
        for e in events.values())


@exclusive_interview
def mark(folder,ask=input,show=print,second=False):
    rows=answers(folder)
    events=ledger(folder)
    if second:
        forecast.check(all(resolved(events,i) for i in range(len(rows))),'请先完成首份标注。')
        if ask('已获本人允许、未看预测及首份标注的另一人请输入 独立复核 。').strip()!='独立复核':
            return
        who='独立复核'
        active=active_indices(folder,events)
    else:
        who=ask('本人自评输入 自评 ，其他人独立标注输入 复核 。').strip()
        forecast.check(who in ('自评','复核'),'未选择标注来源。')
    order=question_order(folder)
    positions={i:n for n,i in enumerate(order,1)}
    for i in order:
        row=rows[i]
        if second:
            if i not in active or store(folder,i,'second'):
                continue
        elif resolved(events,i):
            continue
        b=events[key('b',i)]
        outcome=dict(type='outcome',id=key('o',i),target=key('f',i),prompt=b['prompt'],
                     sequence_position=positions[i],question_index=i+1,label='unclear',
                     reason=row.get('skip','无法判断'),reviewer=who)
        if 'text' in row:
            text=row['text']
            show(b['prompt']+'\n原回答　'+text+'\n观察行为　'+b['observable'])
            code=ask('独立作答且出现输入 y，明确未出现输入 n，见过、受提示或不清楚回车。').strip()
            forecast.check(code in ('y','n',''),'无效标注。')
            if code:
                quote=ask('逐字引文（回车取完整作答） > ').strip() or text
                outcome.update(label='yes' if code=='y' else 'no',quote=quote,text=text,unprompted=True,
                               reason=ask('判断依据 > ').strip())
        if second:
            forecast.fields(outcome,'reason')
            if code:
                forecast.check(quote in text,'引文不在作答中')
            store(folder,i,'second',{k:outcome[k] for k in ('label','reason','quote') if k in outcome})
        else:
            forecast.update(folder,outcome)
    show('已登记。用 show 查看结果。')

def active_indices(folder,events):
    with closing(sqlite3.connect(folder/'history.sqlite')) as db:
        turns,_=forecast.map_history(db)
    withdrawn={e['target'] for e in events.values() if e['type']=='withdraw'}
    return [i for i,row in enumerate(answers(folder)) if 'text' in row
            and not any(key(tag,i) in withdrawn for tag in 'bfo')
            and all(r in turns for r in events[key('f',i)]['refs'])]


def compare(folder,events):
    # Report only after the second pass ends. Never replace primary scores.
    active=active_indices(folder,events)
    second={i:store(folder,i,'second') for i in active}
    if not second or not all(second.values()):
        return None
    labels=[]
    gains=[]
    narrow_gains=[]
    scope_gains=[]
    for i,other in second.items():
        first=events[key('o',i)]['label']
        last=other['label']
        labels.append(dict(question=i+1,first=first,second=last))
        b,f=events[key('b',i)],events[key('f',i)]
        if 'unclear' in (first,last) or 'question_prior' not in b:
            continue
        p,q=b['question_prior'],f['question_adjusted']
        def differences(before,after):
            return [(before-y)**2-(after-y)**2 for y in (int(first=='yes'),int(last=='yes'))]
        gains.append(differences(p,q))
        if b.get('scope_method')==NARROW:
            narrow_gains.append(differences(p,f['narrow_adjusted']))
            # Use the same judgment for both rules on each question.
            scope_gains.append(differences(q,f['narrow_adjusted']))
    common=[r for r in labels if 'unclear' not in (r['first'],r['second'])]
    result=dict(labels=labels,common=len(common),agree=sum(r['first']==r['second'] for r in common))
    for field,rows in [('gain_range',gains),('narrow_gain_range',narrow_gains),('scope_gain_range',scope_gains)]:
        if rows:
            result[field]=[sum(fn(pair) for pair in rows)/len(rows) for fn in (min,max)]
    return result


def scope_report(events,eligible):
    if not any('scope_method' in events[key('b',i)] for i in range(len(TASKS))):
        return None
    groups={}
    for i,anchor in enumerate(ANCHORS):
        b,f=events[key('b',i)],events[key('f',i)]
        forecast.check(b.get('scope_method')==NARROW and b.get('anchor')==anchor,
                       '单概念预测版本不一致。')
        p=b['question_prior']
        hits=f.get('narrow_refs')
        forecast.check(isinstance(hits,list) and set(hits)<=set(f['refs']) and
                       f.get('narrow_adjusted')==(paired.adjust(p) if hits else p) and
                       (not hits or f['question_adjusted']==f['narrow_adjusted']),
                       '单概念预测记录不完整。')
        if b['id'] not in eligible:
            continue
        o=events[key('o',i)]
        y=int(o['label']=='yes')
        groups.setdefault(o['reviewer'],[]).append((i+1,p,f['narrow_adjusted'],y,f['question_adjusted']))
    result={}
    for name,rows in groups.items():
        narrow=paired.evaluate([r[:4] for r in rows])
        changes=[dict(question=i,broad=b,narrow=n,gain=(b-y)**2-(n-y)**2)
                 for i,p,n,y,b in rows if b!=n]
        result[name]=dict(narrow=narrow,changes=changes,
                          leave_one_out=paired.sensitivity([(i,(b-y)**2-(n-y)**2) for i,p,n,y,b in rows]),
                          gain=sum(c['gain'] for c in changes)/len(rows) if changes else None)
    return result


def describe(result):
    text=paired.describe(result)
    for name,group in (result.get('scope_control') or {}).items():
        text+=f"\n{name} · 只匹配一个核心概念时，相对无图逐题对照的平均误差改善 {group['narrow']['improvement']:+.4f}。"
        text+=paired.caution(group['narrow']['leave_one_out'],group['narrow']['adjusted'])
        if not group['changes']:
            text+='两种匹配规则的预测相同，本次无法区分。'
        else:
            for change in group['changes']:
                text+=f"\n第 {change['question']} 题　三概念 {change['broad']:.0%} → 单概念 {change['narrow']:.0%}，误差改善 {change['gain']:+.4f}。"
            text+=f"\n在本组全部计分题上，单概念相对三概念的平均误差改善 {group['gain']:+.4f}。"
            text+=paired.caution(group['leave_one_out'],len(group['changes']))
    review=result.get('comparison')
    if not review:
        return text
    names={'unclear':'未判','yes':'出现','no':'未出现'}
    lines=[text,f"两人均明确判断 {review['common']} 题，其中一致 {review['agree']} 题。"]
    for r in review['labels']:
        if r['first']!=r['second']:
            lines.append(f"第 {r['question']} 题　首份 {names[r['first']]}，第二份 {names[r['second']]}。")
    if 'gain_range' in review:
        lines.append('只看两人均明确判断的题，每题任选一份判断供两种预测共用。下列范围表示平均误差改善，正值有利于前者。')
    for field,name in [('gain_range','三概念相对无图逐题对照'),('narrow_gain_range','单概念相对无图逐题对照'),
                       ('scope_gain_range','单概念相对三概念')]:
        if field in review:
            low,high=review[field]
            lines.append(f'{name}　{low:+.4f} 至 {high:+.4f}。')
            if low<0<high:
                lines.append('标注分歧可以逆转这两种预测的优劣。')
    return '\n'.join(lines)


def summary(folder):
    answers(folder)
    events=ledger(folder)
    forecast.check(all(resolved(events,i) for i in range(len(TASKS))),'尚未完成标注。')
    with closing(sqlite3.connect(folder/'history.sqlite')) as db:
        turns,_=forecast.map_history(db)
    subset=[e for e in events.values() if e['id'].startswith(PREFIX) or e['type']=='withdraw']
    result=forecast.report(subset,turns)['fixed']
    pairs=result['pairs']
    eligible={p['id'] for p in pairs}
    observations=[(events[key('f',i)]['with_map'],int(events[key('o',i)]['label']=='yes'))
                  for i in range(len(TASKS)) if key('b',i) in eligible]
    result['reviewers']=[events.get(key('o',i),{}).get('reviewer') for i in range(len(TASKS))]
    result['matching_gain']=None
    if len({p for p,_ in observations})>1:
        avg=sum(p for p,_ in observations)/len(observations)
        result['matching_gain']=sum((avg-y)**2-(p-y)**2 for p,y in observations)/len(observations)
    result['comparison']=compare(folder,events)
    result['scope_control']=scope_report(events,eligible)
    result['question_control']=paired.summarize(events,eligible,key,len(TASKS))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['ask','mark','second','show'])
    parser.add_argument('--readable',action='store_true',help='用中文解释 show 结果')
    parser.add_argument('--profile',default='personal')
    args=parser.parse_args()
    try:
        forecast.check(args.profile and all(c.isalnum() or c in '_-' for c in args.profile),'非法档案名')
        folder=forecast.ROOT/'sessions'/'atlas'/args.profile
        if args.action=='show':
            result=summary(folder)
            print(describe(result) if args.readable else json.dumps(result,ensure_ascii=False,indent=2))
        else:
            if args.action=='ask':
                collect(folder)
            else:
                mark(folder,second=args.action=='second')
    except (EOFError,KeyboardInterrupt):
        sys.exit('已退出，已登记内容保留。')
    except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
        sys.exit(str(exc))

"""Private, prospective tests of the additional information in an atlas."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def fields(e, *keys):
    for k in keys:
        check(isinstance(e.get(k), str) and e[k].strip(), '缺少字段 '+k)


def probability(e, name):
    p = e.get(name)
    check(type(p) in (float, int) and 0 <= p <= 1, name+' 必须是概率')


def map_history(db):
    seen = set()
    result = {}
    for raw, in db.execute('SELECT data FROM events ORDER BY rowid'):
        e = json.loads(raw)
        if e['type'] == 'turn':
            seen.add(e['prompt'].strip())
            result[e['id']] = e
        elif e['type'] == 'withdraw':
            result.pop(e['target'], None)
    return result, seen


def validate(e, prior, turns, seen):
    kind = e['type']
    if kind == 'baseline':
        fields(e, 'prompt', 'observable', 'source')
        check(e['prompt'].strip() not in seen, '题面已在地图中出现')
        probability(e, 'without_map')
        check(e['source'] in ('independent', 'fixed', 'unblinded'), '需说明对照来源')
        check(not any(p['type']=='baseline' and p['prompt'].strip()==e['prompt'].strip()
                      for p in prior.values()), '同题不可重复登记')
        return
    fields(e, 'target')
    target = e['target']
    check(target in prior, '目标必须已在早先的一次事务中登记')
    parent = prior[target]
    if kind == 'withdraw':
        fields(e,'reason')
        check(parent['type'] != 'withdraw', '撤回不可反转')
    else:
        expected = {'forecast':'baseline', 'outcome':'forecast'}
        check(kind in expected and parent['type']==expected[kind], '事件顺序不符')
    check(not any(p.get('target')==target and p['type'] in (kind,'withdraw') for p in prior.values()),
          '同一目标已登记或被撤回')
    if kind == 'forecast':
        probability(e, 'with_map')
        fields(e,'reason')
        refs=e.get('refs')
        check(isinstance(refs,list) and refs and all(isinstance(r,str) and r in turns for r in refs),
              '请引用当前地图中的有效原话 ID')
        check(parent['prompt'].strip() not in seen,
              '题面已在地图中出现')
    elif kind == 'outcome':
        fields(e,'prompt','reason')
        check(e['prompt']==prior[parent['target']]['prompt'],'实际问题与锁定题面不同')
        check(e.get('label') in ('yes','no','unclear'), '未知结局')
        if e['label']!='unclear':
            fields(e,'text','quote')
            check(e['quote'] in e['text'], '引文不在作答中')
            check(e.get('unprompted') is True,'提示后不能作为独立验证')


def report(events, turns):
    by_target = {e['target']:e for e in events if e['type'] in ('forecast','outcome')}
    removed = {e['target'] for e in events if e['type']=='withdraw'}
    results = {}
    for source in ('independent','fixed','unblinded'):
        pairs, missing = [], {'pending':0, 'unclear':0, 'withdrawn':0}
        for b in events:
            if b['type']!='baseline' or b['source']!=source:
                continue
            f = by_target.get(b['id'])
            o = by_target.get(f['id']) if f else None
            if (any(e and e['id'] in removed for e in (b,f,o)) or
                    (f and any(r not in turns for r in f['refs']))):
                missing['withdrawn']+=1
            elif not o:
                missing['pending']+=1
            elif o['label']=='unclear':
                missing['unclear']+=1
            else:
                y=int(o['label']=='yes')
                pairs.append(dict(id=b['id'],with_map=(f['with_map']-y)**2,
                                  without_map=(b['without_map']-y)**2))
        if not pairs and not sum(missing.values()):
            continue
        means={k:sum(r[k] for r in pairs)/len(pairs) for k in ('without_map','with_map')} if pairs else None
        results[source]=dict(**missing,scored=len(pairs),pairs=pairs,mean_brier=means,
                             improvement=means['without_map']-means['with_map'] if means else None)
    return results


def update(folder, event=None):
    """One event per commit. Keep predictions out of the participant-facing HTML."""
    path=Path(folder)/'history.sqlite'
    check(path.is_file(),'需先有本地地图')
    with closing(sqlite3.connect(path,timeout=30)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS forecasts(id TEXT PRIMARY KEY,data TEXT,created TEXT)')
        turns,seen=map_history(db)
        entries={k:(json.loads(raw),stamp) for k,raw,stamp in
                 db.execute('SELECT id,data,created FROM forecasts ORDER BY rowid')}
        if event is None:
            return report([e for e,_ in entries.values()],turns)
        check(isinstance(event,dict), '一次仅提交一个事件')
        fields(event,'id','type')
        key = event['id']
        raw = canonical(event)
        if key in entries:
            previous,stamp=entries[key]
            check(canonical(previous)==raw,'拒绝改写已登记事件')
        else:
            validate(event,{k:e for k,(e,_) in entries.items()},turns,seen)
            stamp=datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO forecasts VALUES (?,?,?)',(key,raw,stamp))
        return dict(id=key,created=stamp,sha256=sha256(raw.encode()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['record','show'])
    parser.add_argument('--profile',default='personal')
    args=parser.parse_args()
    try:
        check(args.profile and all(c.isalnum() or c in '_-' for c in args.profile),'非法档案名')
        event=json.load(sys.stdin) if args.action=='record' else None
        if args.action=='record':
            check(isinstance(event,dict),'需要一个事件')
        print(json.dumps(update(ROOT/'sessions'/'atlas'/args.profile,event),ensure_ascii=False,indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))

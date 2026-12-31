"""Host-side helper for one short block. See docs/7_TRIAL.md for the walkthrough.

All commands take --session <id> (the folder name under sessions/).

    python -X utf8 trial.py status  --session trial-20261119
    python -X utf8 trial.py open    --session trial-20261119 [--episode kv_budget]
    python -X utf8 trial.py targets --session trial-20261119
    python -X utf8 trial.py answer  --session trial-20261119 --text "用户原话"
    python -X utf8 trial.py evidence --session trial-20261119 --answer answer-01 \\
        --concept supervised_fine_tuning --dimension mechanism --result supported \\
        --quote "原话里的一段" --reason "这句说明了什么"
    python -X utf8 trial.py close   --session trial-20261119 --reason sufficient --summary "..."
    python -X utf8 trial.py report  --session trial-20261119 [--out report.md]

This script only calls engine/session.py. It never invents evidence and never
rewrites user words.
"""
import tempfile
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / 'engine' / 'session.py'
DIMS = ('mechanism', 'application', 'boundary')
RESULTS = ('supported', 'partial', 'misconception', 'unverified')


def engine(*args):
    result = subprocess.run([sys.executable, '-X', 'utf8', str(ENGINE), *map(str, args)],
                            capture_output=True, text=True, encoding='utf-8', cwd=str(ROOT))
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit(result.stderr.strip() or 'engine call failed')
    return json.loads(result.stdout)


def state_path(session):
    path = ROOT / 'sessions' / session / 'state.json'
    if not path.exists():
        raise SystemExit('no such session: ' + str(path))
    return path


def apply(state, event):
    # Concurrent commands must never overwrite one another's event payloads.
    with tempfile.TemporaryDirectory(dir=state.parent) as folder:
        path = Path(folder) / 'event.json'
        path.write_text(json.dumps(event, ensure_ascii=False), encoding='utf-8')
        return engine('apply', '--state', state, '--event-file', path)


def next_id(state, prefix, digits=2):
    """Pick the next free ordinal for an event id, so retries do not collide."""
    data = json.loads(state.read_text(encoding='utf-8'))
    used = {e['id'] for e in data['events']}
    n = 1
    while ('%s-%0*d' % (prefix, digits, n)) in used:
        n += 1
    return '%s-%0*d' % (prefix, digits, n)


def episode_rubric(data, episode_id):
    for spec in data['deck']['episodes']:
        if spec['id'] == episode_id:
            return spec
    return None


def cmd_status(args):
    state = state_path(args.session)
    receipt = engine('status', '--state', state)
    pending = receipt.get('pending') or {}
    print('阶段：' + receipt['phase'])
    print('已完成块数：' + str(receipt['completed_episodes']) + '／' + str(receipt['budget']['max_episodes']))
    if pending:
        print('当前块：' + pending['episode_id'] + '（用户轮次 ' + str(pending['user_turns']) + '）')
        last = pending.get('last_turn')
        if last:
            print('最近一轮：' + last['id'] + ' ' + last.get('intent', last['role']) + ' ' + last['text'])
        else:
            print(pending['opening'])
        print('已记证据：' + str(len(pending['evidence'])) + ' 条')
    else:
        print('当前没有打开的块。')
    # A deferred optional rating needs an unambiguous target.
    if receipt.get('unrated_closed'):
        print('可选补填自评的已结束块：' + ', '.join(receipt['unrated_closed']) +
              '（建议用 rate --episode 指定是哪一块）')
    nxt = receipt.get('next', {})
    if nxt.get('candidates'):
        print('下一块可挑：' + ', '.join(c['episode_id'] for c in nxt['candidates']))
    elif nxt.get('reason'):
        print('下一块：' + nxt['reason'])
    return 0


def cmd_open(args):
    """Open one more block after the previous one closed."""
    state = state_path(args.session)
    picked = engine('pick', '--state', state)
    candidates = [c['episode_id'] for c in (picked.get('candidates') or [])]
    if not candidates:
        raise SystemExit('没有可开的块：' + str(picked.get('reason')))
    episode_id = args.episode or candidates[0]
    if episode_id not in candidates:
        raise SystemExit('这块现在挑不了：' + episode_id + '（可挑：' + ', '.join(candidates) + '）')
    receipt = apply(state, {'id': next_id(state, 'open'), 'type': 'open', 'episode_id': episode_id})
    print(receipt['message'])
    print()
    print('---')
    print('这处题目：' + episode_id)
    print('下一手：把体验者的话逐字记成 answer 事件，再按 references/judge.md 记证据。')
    return 0


def cmd_targets(args):
    """Show what this block can observe. Host only: never read this out to the user."""
    state = state_path(args.session)
    data = json.loads(state.read_text(encoding='utf-8'))
    if data['active_episode'] is None:
        raise SystemExit('no open block; run start.py or pick + open first')
    ep = data['episodes'][data['active_episode']]
    spec = episode_rubric(data, ep['episode_id'])
    print('块：' + spec['title'] + '（' + spec['id'] + '）')
    print('用户已经说过的话：' + str(ep['user_turns']) + ' 轮，证据 ' + str(len(ep['evidence'])) + ' 条')
    print()
    print('本块可以观察的目标（后台可见，不要念给用户）：')
    for item in spec['rubric']:
        print('- ' + item['concept_id'] + ' / ' + item['dimension'])
        print('    判据：' + item['criterion'])
        if item.get('acceptable_alternatives'):
            print('    也算对的别的说法：' + '；'.join(item['acceptable_alternatives']))
    seen = {(x['concept_id'], x['dimension']) for x in ep['evidence']
            if not x.get('retracted') and x['support'] == 'independent' and x['result'] != 'unverified'}
    open_targets = [(i['concept_id'], i['dimension']) for i in spec['rubric'] if (i['concept_id'], i['dimension']) not in seen]
    print()
    print('还缺直接依据的目标：' + (', '.join(c + '/' + d for c, d in open_targets) or '无'))
    return 0


def cmd_answer(args):
    state = state_path(args.session)
    text = args.text
    if not text.strip():
        raise SystemExit('answer text must be the user\'s own words, not empty')
    event = {'id': next_id(state, 'answer'), 'type': 'answer', 'text': text,
             'intent': args.intent}
    receipt = apply(state, event)
    print('已记录用户原话（' + event['id'] + '）。')
    if receipt.get('resolution'):
        for field in ('answer', 'why', 'limits'):
            print(receipt['resolution'][field])
    print('下一手：' + str(receipt.get('next_action')))
    return 0


def cmd_evidence(args):
    if args.dimension not in DIMS:
        raise SystemExit('dimension 必须是 ' + ' / '.join(DIMS))
    if args.result not in RESULTS:
        raise SystemExit('result 必须是 ' + ' / '.join(RESULTS))
    state = state_path(args.session)
    data = json.loads(state.read_text(encoding='utf-8'))
    ep = data['episodes'][data['active_episode']]
    answers = [t for t in ep['turns'] if t['id'] == args.answer]
    if not answers:
        raise SystemExit('找不到这条原答：' + args.answer)
    if args.quote and args.quote not in answers[0]['text']:
        raise SystemExit('quote 必须是用户原话里连续的一段，不能改写')
    event = {'id': next_id(state, 'evidence'), 'type': 'evidence', 'answer_id': args.answer,
             'concept_id': args.concept, 'dimension': args.dimension, 'result': args.result,
             'quote': args.quote or '', 'reason': args.reason}
    receipt = apply(state, event)
    accepted = receipt['accepted']
    print('已记一条依据：' + accepted['concept_id'] + ' / ' + accepted['dimension'] +
          ' / ' + accepted['result'] + '（' + accepted['support'] + '）')
    return 0


def cmd_close(args):
    state = state_path(args.session)
    summary = args.summary
    if not summary.strip():
        raise SystemExit('close 需要 summary：按 references/examiner.md:44 写一句到哪一步、一句还剩什么没验')
    lowered = summary
    for word in ('额度', '配额', '上限已用完', '余额'):
        if word in lowered:
            raise SystemExit('收尾不要出现「' + word + '」这类说法')
    if summary.strip().endswith('？') or summary.strip().endswith('?'):
        raise SystemExit('收尾停在结果上，不要用问句结尾（references/examiner.md:44）')
    event = {'id': next_id(state, 'close'), 'type': 'close', 'reason': args.reason, 'summary': summary}
    receipt = apply(state, event)
    print(summary)
    print('这一块已收住。下一手：' + str(receipt.get('next_action')))
    return 0


def cmd_pause(args):
    state = state_path(args.session)
    apply(state, {'id': next_id(state, 'pause'), 'type': 'pause'})
    print('已暂停，当前请求保留。')
    return 0


def cmd_resume(args):
    state = state_path(args.session)
    receipt = apply(state, {'id': next_id(state, 'resume'), 'type': 'resume'})
    print('已恢复；下一手：' + str(receipt.get('next_action')))
    return 0


RATING_LABELS = {'can_explain': '能讲清', 'unsure': '不太确定', 'cannot': '讲不清'}


def cmd_rate(args):
    """Record the self rating and print, in words, which block it landed on."""
    state = state_path(args.session)
    event = {'id': next_id(state, 'rate'), 'type': 'self_rating', 'value': args.value,
             'text': args.text}
    if args.episode:
        event['episode_id'] = args.episode
    try:
        receipt = apply(state, event)
    except SystemExit:
        # engine() already wrote the refusal to stderr; it names the block it would
        # have used. Only the host-side next step is added here, once.
        sys.stderr.write('先按上面名单用 --episode 指定；不具名的评分只落在已经'
                         '说过话的当前块。\n')
        return 2
    target = receipt.get('rating_target') or {}
    print('自评：' + RATING_LABELS.get(args.value, args.value))
    print('记在哪一块：' + str(target.get('episode_id')) + '（' + str(target.get('episode_status')) +
          '；按 ' + str(target.get('named_by')) + ' 选定）')
    if target.get('block_in_progress') is None:
        print('此刻没有进行中的块，所以它落在了上面那一块。')
    elif target.get('same_as_block_in_progress'):
        print('就是现在这块。')
    else:
        print('注意：现在正在聊的是 ' + str(target['block_in_progress']) +
              '，评分记到了 ' + str(target.get('episode_id')) + '。')
    if receipt.get('self_rating', {}).get('after_reveal'):
        print('这是看到解释之后补填的，报告里会标成回顾，不是预估。')
    elif receipt.get('self_rating', {}).get('after_close'):
        print('这是这一块结束时补填的，报告里会标明。')
    print('下一手：' + str(receipt.get('next_action')))
    return 0


def cmd_report(args):
    state = state_path(args.session)
    out = Path(args.out).resolve() if args.out else (state.parent / 'report.md')
    cmd = ['report', '--state', state, '--out', out]
    if args.synthesis:
        cmd += ['--synthesis', args.synthesis]
    engine(*cmd)
    print(('报告：' if args.synthesis else '证据草稿（需补主题归纳）：') + str(out))
    print('无总分；未验部分列为未知，不当作缺点。')
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('status', 'targets', 'pause'):
        sub.add_parser(name).add_argument('--session', required=True)
    op = sub.add_parser('open')
    op.add_argument('--session', required=True)
    op.add_argument('--episode', help='要开哪一块；省略就用 pick 的第一块')
    answer = sub.add_parser('answer')
    answer.add_argument('--session', required=True)
    answer.add_argument('--text', required=True, help='用户原话，逐字'
                        )
    answer.add_argument('--intent', default='answer',
                        choices=['answer', 'clarify', 'inspect', 'calculate', 'hint', 'reveal', 'stop', 'pause', 'skip'])
    ev = sub.add_parser('evidence')
    ev.add_argument('--session', required=True)
    ev.add_argument('--answer', required=True)
    ev.add_argument('--concept', required=True)
    ev.add_argument('--dimension', required=True)
    ev.add_argument('--result', required=True)
    ev.add_argument('--quote', default='')
    ev.add_argument('--reason', required=True)
    cl = sub.add_parser('close')
    cl.add_argument('--session', required=True)
    cl.add_argument('--reason', default='sufficient',
                    choices=['sufficient', 'user_reveal', 'ambiguous', 'skip'])
    cl.add_argument('--summary', required=True)
    sub.add_parser('resume').add_argument('--session', required=True)
    ra = sub.add_parser('rate')
    ra.add_argument('--session', required=True)
    ra.add_argument('--value', required=True, choices=['can_explain', 'unsure', 'cannot'])
    ra.add_argument('--text', default='')
    ra.add_argument('--episode', help='评分属于哪一块；省略则由引擎判断，判断不了会拒绝')
    rep = sub.add_parser('report')
    rep.add_argument('--session', required=True)
    rep.add_argument('--out')
    rep.add_argument('--synthesis')
    args = parser.parse_args(argv)
    return {'status': cmd_status, 'pause': cmd_pause, 'open': cmd_open, 'targets': cmd_targets, 'answer': cmd_answer,
            'evidence': cmd_evidence, 'close': cmd_close, 'resume': cmd_resume, 'rate': cmd_rate,
            'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())

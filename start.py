"""One command to open a short block and show the first screen.

Run from the project root:

    python -X utf8 start.py

The script does init -> pick -> open, keeps all engine JSON out of the way,
and prints only what the user is supposed to see. The state lives under
sessions/<id>/state.json so a block can be resumed, validated and reported.
"""
import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / 'engine' / 'session.py'


def engine(*args):
    result = subprocess.run([sys.executable, '-X', 'utf8', str(ENGINE), *map(str, args)],
                            capture_output=True, text=True, encoding='utf-8', cwd=str(ROOT))
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit('engine call failed: ' + ' '.join(map(str, args)))
    return json.loads(result.stdout)


def apply(state, event):
    path = state.parent / 'event.json'
    path.write_text(json.dumps(event, ensure_ascii=False), encoding='utf-8')
    return engine('apply', '--state', state, '--event-file', path)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', help='session id; defaults to a timestamp')
    parser.add_argument('--goal', default='请出一道题，评估我对大模型的理解')
    parser.add_argument('--episodes', type=int, default=2, help='how many short blocks this sitting allows')
    parser.add_argument('--max-turns', type=int, default=6)
    parser.add_argument('--json', action='store_true', help='print the raw receipt instead of the screen')
    args = parser.parse_args(argv)

    session_id = args.session or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder = ROOT / 'sessions' / session_id
    if folder.exists():
        raise SystemExit('session already exists: ' + str(folder) + ' (pick another id)')
    folder.mkdir(parents=True)
    state = folder / 'state.json'

    engine('init', '--graph', ROOT / 'data' / 'concepts.yaml', '--episodes', ROOT / 'data' / 'episodes.json',
           '--out', state, '--goal', args.goal, '--max-episodes', args.episodes, '--max-turns', args.max_turns)
    picked = engine('pick', '--state', state)
    if not picked.get('candidates'):
        raise SystemExit('no episode available: ' + str(picked.get('reason')))
    first = picked['candidates'][0]['episode_id']
    opened = apply(state, {'id': 'open-1', 'type': 'open', 'episode_id': first})

    if args.json:
        print(json.dumps({'session': session_id, 'state': str(state), 'opening': opened}, ensure_ascii=False, indent=2))
        return 0

    print('（这是一个短块的开始。你按平常讲话的方式说想法就行，不用算数字；想听解释随时说。）')
    print()
    print(opened['message'])
    return 0


if __name__ == '__main__':
    sys.exit(main())

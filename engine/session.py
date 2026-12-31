#!/usr/bin/env python3
"""Local, dependency-free evidence sessions. The host handles language; this CLI
persists actions and guards provenance, closure, budgets and replay. See --help.
Legacy state.py probabilities are intentionally not imported into judgments.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from state import load_data, topology

DIMS = ('mechanism', 'application', 'boundary')
RESULTS = ('supported', 'partial', 'misconception', 'unverified')
INTENTS = ('answer', 'clarify', 'inspect', 'calculate', 'hint', 'reveal', 'stop', 'pause', 'skip')
RATINGS = ('can_explain', 'unsure', 'cannot')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value, name):
    require(isinstance(value, str) and bool(value.strip()), name + ' must be nonempty text')
    return value


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as out:
            temporary = out.name
            json.dump(value, out, ensure_ascii=False, sort_keys=True, indent=2)
            out.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def locked(path):
    lock = Path(str(path) + '.lock')
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ValueError('session locked; inspect the owning process before removing a stale .lock')
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def validate_deck(deck, nodes):
    require(isinstance(deck, dict) and deck.get('version') == 1, 'episode package version must be 1')
    nonempty(deck.get('domain'), 'domain')
    episodes = deck.get('episodes')
    require(isinstance(episodes, list) and bool(episodes), 'episodes must be a nonempty list')
    seen = set()
    for ep in episodes:
        eid = nonempty(ep.get('id'), 'episode id')
        require(eid not in seen, 'duplicate episode id')
        seen.add(eid)
        nonempty(ep.get('title'), 'title')
        nonempty(ep.get('opening'), 'opening')
        require(ep.get('availability', 'active') in ('active', 'quarantined'), 'invalid episode availability')
        require(ep.get('format') in ('open_question', 'comparison', 'thought_experiment'), 'unknown episode format')
        concepts = ep.get('concepts')
        require(isinstance(concepts, list) and 1 <= len(concepts) <= 3 and len(set(concepts)) == len(concepts), 'episode needs 1-3 distinct concepts')
        require(set(concepts) <= nodes.keys(), 'episode has unknown concept')
        world = ep.get('world')
        require(isinstance(world, dict) and isinstance(world.get('facts'), dict), 'world.facts must be an object')
        for text in world['facts'].values():
            nonempty(text, 'world fact')
        observations = world.get('observations')
        require(isinstance(observations, list), 'observations must be a list')
        oids = set()
        for obs in observations:
            oid = nonempty(obs.get('id'), 'observation id')
            require(oid not in oids, 'duplicate observation')
            oids.add(oid)
            nonempty(obs.get('text'), 'observation text')
            require(obs.get('kind') in ('observation', 'calculation', 'hint'), 'unknown observation kind')
            require(type(obs.get('reveals')) is bool, 'observation.reveals must be boolean')
            require(isinstance(obs.get('requests'), list) and all(isinstance(x, str) for x in obs['requests']), 'observation requests must be text examples')
        rubric = ep.get('rubric')
        require(isinstance(rubric, list) and bool(rubric), 'rubric is required')
        for item in rubric:
            require(item.get('concept_id') in concepts and item.get('dimension') in DIMS, 'invalid rubric target')
            nonempty(item.get('criterion'), 'criterion')
            require(isinstance(item.get('acceptable_alternatives'), list), 'acceptable_alternatives must be listed')
        for key in ('answer', 'why', 'limits'):
            nonempty(ep.get('resolution', {}).get(key), 'resolution.' + key)
        require(isinstance(ep.get('source_refs'), list) and bool(ep['source_refs']), 'source_refs are required')
        for source in ep['source_refs']:
            nonempty(source, 'source ref')


def initialize(deck_path, graph_path=None, goal='', focus=(), max_turns=6, max_episodes=2):
    deck = read_json(deck_path)
    graph = load_data(graph_path) if graph_path else deck.get('concepts')
    if isinstance(graph, dict):
        graph = graph.get('concepts', graph.get('nodes'))
    require(isinstance(graph, list) and bool(graph), 'provide --graph or package concepts')
    nodes = {}
    for c in graph:
        key = nonempty(c.get('id'), 'concept id')
        require(key not in nodes, 'duplicate concept')
        require(c.get('importance') in ('high', 'medium', 'low'), 'invalid importance')
        require(isinstance(c.get('requires'), list), 'requires must be a list')
        nonempty(c.get('name'), 'concept name')
        nodes[key] = {'concept': c}
    topology(nodes)
    validate_deck(deck, nodes)
    exclusions = []
    if graph_path:
        audit_path = Path(graph_path).with_name('graph_audit.json')
        if audit_path.exists() and Path(graph_path).name == read_json(audit_path).get('graph_file', 'concepts.yaml'):
            audit = read_json(audit_path)
            actual_hash = hashlib.sha256(Path(graph_path).read_bytes()).hexdigest()
            require(audit.get('graph_sha256') == actual_hash, 'graph audit is stale; refresh it or use an unaudited package explicitly')
            exclusions = audit.get('known_questionable_dependencies', [])
    require(set(focus) <= nodes.keys(), 'unknown focus concept')
    require(type(max_turns) is int and 1 <= max_turns <= 20, 'max-turns must be 1..20')
    require(type(max_episodes) is int and 1 <= max_episodes <= 10, 'max-episodes must be 1..10')
    return {'version': 2, 'revision': 0, 'goal': nonempty(goal, 'goal'), 'focus': list(focus),
            'graph': {'hash': digest(nodes), 'nodes': nodes, 'dependency_exclusions': exclusions},
            'deck': deck, 'deck_hash': digest(deck),
            'budget': {'max_turns': max_turns, 'max_episodes': max_episodes},
            'initial_budget': {'max_turns': max_turns, 'max_episodes': max_episodes},
            'phase': 'ready', 'active_episode': None, 'episodes': [], 'events': []}


def episode_spec(state, eid):
    found = next((e for e in state['deck']['episodes'] if e['id'] == eid), None)
    require(found is not None, 'unknown episode')
    return found


def current(state):
    require(state['active_episode'] is not None, 'no active episode')
    return state['episodes'][state['active_episode']]


def event_by_id(state, eid):
    found = next((e for e in state['events'] if e['id'] == eid), None)
    require(found is not None, 'unknown event id: ' + str(eid))
    return found


def delivered_explanation(ep):
    """True once this episode's explanation has been handed to the user (#3254).

    The stamp asks "was the explanation already delivered when the rating was given",
    so it reads that fact from the state - a closed episode carrying its answer, why
    and limits - instead of enumerating closure reasons. A new reason that delivers an
    explanation must therefore not need an edit here, and cannot silently flip the
    stamp to false.
    """
    if ep.get('status') != 'closed':
        return False
    resolution = ep.get('resolution') or {}
    return all(isinstance(resolution.get(k), str) and resolution[k].strip()
               for k in ('answer', 'why', 'limits'))


def closing_action(state):
    """The action a just-closed episode publishes; one place, so a late rating matches."""
    return 'rest' if state['phase'] != 'ready' else 'offer_rest_or_continue'


def close_episode(state, ep, reason, summary=''):
    require(ep['status'] == 'open', 'episode already closed')
    ep['status'] = 'closed'
    ep['reason'] = reason
    ep['summary'] = summary
    ep['resolution'] = copy.deepcopy(episode_spec(state, ep['episode_id'])['resolution'])
    ep['closed_at'] = state['revision'] + 1
    state['active_episode'] = None
    if reason == 'stop':
        state['phase'] = 'paused'
    elif len(state['episodes']) >= state['budget']['max_episodes']:
        state['phase'] = 'complete'
    else:
        state['phase'] = 'ready'
    return {'resolution': ep['resolution'], 'reason': reason, 'summary': summary,
            'next_action': closing_action(state)}


def support_for(state, ep, answer, concept_id):
    earlier = [x for x in ep['turns'] if x['seq'] < answer['seq']]
    if any(x.get('reveals') or x.get('kind') == 'hint' for x in earlier):
        return 'hinted'
    for other in state['episodes']:
        if other is ep or other.get('closed_at', answer['seq'] + 1) >= answer['seq']:
            continue
        if concept_id in episode_spec(state, other['episode_id'])['concepts']:
            return 'transfer_after_reveal'
    return 'independent'


def unnamed_rating_target(state):
    """Which block an unnamed rating is about; refuse rather than guess when unclear.

    Before #4567 an unnamed rating went to the block in progress, always. After a
    `stop` -> `resume` the host is told `ready`, opens the next block, and fills in the
    rating it still owes the finished one: that rating was bound to the *new* block in
    silence and stamped after_close=false, a retrospective recorded as a prediction.
    Guessing cannot be made safe, because the ordinary case -- the opening asks for a
    rating before anything is said -- sits in the same position. So the rule is:

      block in progress, already has a user turn  -> here (the ordinary case)
      block in progress, no user turn, and a closed block is unrated
                                                 -> REFUSED; the message names both
      nothing in progress, exactly one unrated closed block
                                                 -> that block (the deferral, #4560)
      nothing in progress, several                 -> REFUSED; name the episode
      nothing in progress, all closed blocks rated -> the single block, so the
                                                     once-per-block guard speaks
    """
    active = state['active_episode']
    unrated = [x for x in state['episodes'] if x['status'] == 'closed' and 'self_rating' not in x]
    if active is not None:
        ep = current(state)
        if ep['turns'] or not unrated:
            return ep, 'block-in-progress'
        raise ValueError('name the episode the rating belongs to: nothing has been said in the '
                         'block in progress (' + ep['episode_id'] + '), and the closed block(s) '
                         'still waiting for a rating are: ' + '、'.join(x['episode_id'] for x in unrated) +
                         '. An unnamed rating here would have been recorded on ' + ep['episode_id'] + '.')
    if len(unrated) == 1:
        return unrated[0], 'only-unrated-closed-block'
    if not unrated and len(state['episodes']) == 1:
        return state['episodes'][0], 'only-closed-block'
    raise ValueError('more than one episode here; name the episode the rating belongs to: ' +
                     '、'.join(x['episode_id'] for x in (unrated or state['episodes'])))


def apply_event(state, event, expected_revision=None, *, _replay=False):
    """Transactional pure function: returns a new state and a replay-safe receipt."""
    require(state.get('version') == 2, 'legacy state is read-only; start a v2 session')
    require(isinstance(event, dict), 'event must be an object')
    eid = nonempty(event.get('id'), 'event.id')
    etype = nonempty(event.get('type'), 'event.type')
    for previous in state['events']:
        if previous['id'] == eid:
            require(previous['input'] == event, 'event id reused with different input')
            return copy.deepcopy(state), copy.deepcopy(previous['receipt'])
    if expected_revision is not None:
        require(state['revision'] == expected_revision, 'revision conflict; reload state')
    state = copy.deepcopy(state)
    seq = state['revision'] + 1
    budget_pending = state['active_episode'] is not None and current(state).get('budget_paused', False)
    allowed_paused = etype in ('pause', 'resume', 'extend', 'evidence', 'retract') or (budget_pending and etype in ('observe', 'close'))
    late_rating = etype == 'self_rating' and state['active_episode'] is None and event.get('episode_id') is not None
    require(state['phase'] != 'paused' or allowed_paused or late_rating, 'session paused; resume first')
    receipt = {}
    ep = None
    if etype == 'open':
        require(state['phase'] == 'ready' and state['active_episode'] is None, 'finish current episode or resume first')
        require(len(state['episodes']) < state['budget']['max_episodes'], 'block budget reached; start a new block explicitly')
        spec = episode_spec(state, event.get('episode_id'))
        require(spec.get('availability', 'active') == 'active', 'episode quarantined after task-design review')
        require(not any(e['episode_id'] == spec['id'] for e in state['episodes']), 'episode already used')
        if state['focus']:
            require(set(spec['concepts']) & set(state['focus']), 'episode outside chosen focus')
        ep = {'episode_id': spec['id'], 'status': 'open', 'turns': [], 'evidence': [],
              'questions': 1, 'user_turns': 0, 'turn_limit': state['budget']['max_turns'], 'opened_at': seq}
        state['episodes'].append(ep)
        state['active_episode'] = len(state['episodes']) - 1
        state['phase'] = 'active'
        receipt = {'message': spec['opening'], 'facts': spec['world']['facts'], 'next_action': 'wait_for_user'}
    elif etype == 'answer':
        ep = current(state)
        text = nonempty(event.get('text'), 'answer text')
        intent = event.get('intent', 'answer')
        # Only unambiguous standalone controls are normalized automatically.
        if intent == 'answer':
            controls = {'不知道': 'reveal', '我不知道': 'reveal', '告诉我吧': 'reveal',
                        '直接告诉我': 'reveal', '不想想了': 'reveal', '算了你说吧': 'reveal',
                        '先停一下': 'pause', '休息一下': 'pause'}
            intent = controls.get(text.strip().rstrip('。.!！ '), intent)
        require(intent in INTENTS, 'unknown answer intent')
        ep['user_turns'] += 1
        ep['turns'].append({'id': eid, 'seq': seq, 'role': 'user', 'text': text, 'intent': intent})
        if intent in ('reveal', 'stop', 'skip'):
            receipt = close_episode(state, ep, intent)
        elif intent == 'pause':
            state['phase'] = 'paused'
            receipt = {'next_action': 'rest', 'message': '先停在这里，回来可以接着说，也可以直接看这一处的解释。'}
        elif ep['user_turns'] >= ep['turn_limit']:
            ep['budget_paused'] = True
            state['phase'] = 'paused'
            receipt = {'next_action': 'finish_pending_then_offer_rest', 'pending_intent': intent, 'offer_rest': True}
        else:
            receipt = {'next_action': {'answer': 'judge_or_close', 'clarify': 'clarify_task',
                       'inspect': 'return_observation', 'calculate': 'calculate_for_user',
                       'hint': 'offer_hint'}.get(intent), 'answer_id': eid}
    elif etype == 'self_rating':
        # A rating is optional and may arrive after the episode closed (#3254). Refusing
        # it loses the most natural moment to ask; accepting it needs the *when* to be
        # recorded, or the report would present a retrospective as a prediction.
        target = event.get('episode_id')
        if target is not None:
            ep = next((x for x in state['episodes'] if x['episode_id'] == target), None)
            require(ep is not None, 'unknown episode id: ' + str(target))
            named_by = 'caller'
        else:
            require(state['episodes'], 'no active episode')
            ep, named_by = unnamed_rating_target(state)
        require('self_rating' not in ep, 'self rating already recorded for this episode')
        require(event.get('value') in RATINGS, 'invalid self rating value')
        text = event.get('text', '')
        require(isinstance(text, str), 'self rating text must be text')
        closed_at = ep.get('closed_at')
        after_close = closed_at is not None and closed_at <= seq
        ep['self_rating'] = {'value': event['value'], 'text': text, 'after_close': after_close,
                             'after_reveal': after_close and delivered_explanation(ep)}
        if after_close:
            # Nothing is pending inside the *rated* block. If a newer block is already in
            # progress, 'rest' would close a sitting that is still open (#4567).
            receipt = {'self_rating': ep['self_rating'],
                       'next_action': 'wait_for_user' if state['active_episode'] is not None else closing_action(state)}
        else:
            receipt = {'self_rating': ep['self_rating'], 'next_action': ({'answer': 'judge_or_close', 'clarify': 'clarify_task', 'inspect': 'return_observation', 'calculate': 'calculate_for_user', 'hint': 'offer_hint'}.get(ep['turns'][-1].get('intent'), 'wait_for_user') if ep['turns'] and ep['turns'][-1].get('role') == 'user' else 'wait_for_user')}
        # Where the rating landed, said plainly: a reader must not have to infer it.
        # 'named_by' is how the engine chose the block; 'block_in_progress' is what
        # the host is looking at right now (#4567).
        in_progress = state['episodes'][state['active_episode']] if state['active_episode'] is not None else None
        receipt['rating_target'] = {'episode_id': ep['episode_id'], 'episode_status': ep['status'],
                                    'named_by': named_by, 'block_in_progress': None,
                                    'same_as_block_in_progress': False}
        if in_progress is not None:
            receipt['rating_target']['block_in_progress'] = in_progress['episode_id']
            receipt['rating_target']['same_as_block_in_progress'] = ep['episode_id'] == in_progress['episode_id']
    elif etype in ('observe', 'prompt'):
        ep = current(state)
        previous = ep['turns'][-1] if ep['turns'] else None
        require(previous and previous['role'] == 'user', 'wait for a user turn before another assistant turn')
        if etype == 'observe':
            require(event.get('request_id') == previous['id'], 'observation must answer the pending user request')
            require(previous['intent'] in ('answer', 'inspect', 'calculate', 'hint', 'clarify'), 'observation requires a pending user turn')
            spec = episode_spec(state, ep['episode_id'])
            obs = next((o for o in spec['world']['observations'] if o['id'] == event.get('observation_id')), None)
            if event.get('observation_id') == 'unknown':
                obs = {'text': '这个思考实验没有设定这项观察；可以把它保留为未知，或讨论两种可能，不影响对你的判断。', 'kind': 'observation', 'reveals': False}
            require(obs is not None, 'unknown observation id; use unknown for an unspecified fact')
            ep['turns'].append({'id': eid, 'seq': seq, 'role': 'assistant',
                                'text': obs['text'], 'kind': obs['kind'], 'reveals': obs['reveals'],
                                'observation_id': event['observation_id']})
            receipt = {'message': obs['text'], 'next_action': 'wait_for_user'}
        else:
            purpose = event.get('purpose')
            require(purpose in ('clarify', 'probe', 'hint'), 'invalid prompt purpose')
            require(previous['intent'] not in ('reveal', 'stop', 'skip'), 'answer request takes priority over probing')
            text = nonempty(event.get('text'), 'prompt text')
            if purpose == 'probe':
                require(ep['questions'] < 3, 'probe budget reached; close with explanation')
                ep['questions'] += 1
            ep['turns'].append({'id': eid, 'seq': seq, 'role': 'assistant', 'text': text,
                                'kind': purpose, 'reveals': purpose == 'hint'})
            receipt = {'message': text, 'next_action': 'wait_for_user'}
    elif etype == 'evidence':
        answer_event = event_by_id(state, event.get('answer_id'))
        require(answer_event['input']['type'] == 'answer', 'evidence must reference a user answer')
        matches = [(e, t) for e in state['episodes'] for t in e['turns'] if t['id'] == event['answer_id']]
        require(len(matches) == 1, 'answer is not uniquely located')
        ep, answer = matches[0]
        require(answer['intent'] == 'answer', 'clarification, requests and giving up are not ability evidence')
        spec = episode_spec(state, ep['episode_id'])
        require(event.get('concept_id') in spec['concepts'], 'evidence concept outside episode')
        require(event.get('dimension') in DIMS and event.get('result') in RESULTS, 'invalid evidence dimension/result')
        require(any(r['concept_id'] == event['concept_id'] and r['dimension'] == event['dimension'] for r in spec['rubric']), 'dimension not observed by this task')
        reason = nonempty(event.get('reason'), 'evidence reason')
        quote = event.get('quote', '')
        require(isinstance(quote, str), 'quote must be text')
        if event['result'] != 'unverified':
            require(bool(quote.strip()) and quote in answer['text'], 'quote must be an exact substring of the referenced answer')
        elif quote:
            require(quote in answer['text'], 'quote not in referenced answer')
        require(not any(x['answer_id'] == answer['id'] and x['concept_id'] == event['concept_id'] and x['dimension'] == event['dimension'] and not x.get('retracted') for x in ep['evidence']), 'duplicate evidence; retract before replacing')
        evidence = {k: event[k] for k in ('answer_id', 'concept_id', 'dimension', 'result', 'reason')}
        evidence.update({'id': eid, 'quote': quote, 'support': support_for(state, ep, answer, event['concept_id']),
                         'start': answer['text'].find(quote) if quote else None,
                         'end': answer['text'].find(quote) + len(quote) if quote else None,
                         'scope': spec['title']})
        ep['evidence'].append(evidence)
        receipt = {'accepted': evidence, 'next_action': 'continue_or_close'}
    elif etype == 'retract':
        evidence = [x for e in state['episodes'] for x in e['evidence'] if x['id'] == event.get('evidence_id')]
        require(len(evidence) == 1, 'unknown evidence id')
        evidence[0]['retracted'] = nonempty(event.get('reason'), 'retraction reason')
        receipt = {'retracted': event['evidence_id']}
    elif etype == 'close':
        ep = current(state)
        reason = event.get('reason')
        require(reason in ('sufficient', 'user_reveal', 'ambiguous', 'skip'), 'invalid closure reason')
        if reason == 'sufficient':
            require(bool([x for x in ep['evidence'] if not x.get('retracted')]), 'record evidence before sufficient closure')
        receipt = close_episode(state, ep, reason, event.get('summary', ''))
    elif etype == 'pause':
        require(_replay or state['phase'] != 'complete', 'session is complete; it cannot be paused')
        state['phase'] = 'paused'
        if state['active_episode'] is not None:
            current(state)['budget_paused'] = False
        receipt = {'next_action': 'rest'}
    elif etype == 'extend':
        require(state['active_episode'] is None, 'resume or finish the pending episode first')
        nonempty(event.get('text'), 'explicit continuation request')
        extra = event.get('episodes', 2)
        require(type(extra) is int and 1 <= extra <= 4, 'extend by 1..4 episodes')
        state['budget']['max_episodes'] = max(state['budget']['max_episodes'], len(state['episodes'])) + extra
        state['phase'] = 'ready'
        receipt = {'next_action': 'offer_next_episode', 'budget': state['budget']}
    elif etype == 'resume':
        require(state['phase'] == 'paused', 'session is not paused')
        state['phase'] = 'active' if state['active_episode'] is not None else ('complete' if len(state['episodes']) >= state['budget']['max_episodes'] else 'ready')
        if state['active_episode'] is not None:
            ep = current(state)
            ep['turn_limit'] = max(ep['turn_limit'], ep['user_turns'] + state['budget']['max_turns'])
            ep['budget_paused'] = False
        receipt = {'next_action': 'restore_current_turn' if state['active_episode'] is not None else state['phase']}
    else:
        raise ValueError('unknown event type')
    state['revision'] = seq
    receipt['revision'] = seq
    if ep is not None:
        receipt['episode_id'] = ep['episode_id']
    state['events'].append({'id': eid, 'seq': seq, 'input': copy.deepcopy(event), 'receipt': copy.deepcopy(receipt)})
    return state, receipt


def validate(state):
    require(state.get('version') == 2, 'not a v2 session; legacy artifacts are read-only')
    require(state['deck_hash'] == digest(state['deck']), 'episode snapshot hash mismatch')
    require(state['graph']['hash'] == digest(state['graph']['nodes']), 'graph snapshot hash mismatch')
    # JSON is saved with sorted keys; graph hash must be independent of node ordering.
    validate_deck(state['deck'], state['graph']['nodes'])
    baseline = copy.deepcopy(state)
    baseline['budget'] = copy.deepcopy(state['initial_budget'])
    baseline.update({'revision': 0, 'phase': 'ready', 'active_episode': None, 'episodes': [], 'events': []})
    for index, event in enumerate(state['events'], 1):
        require(event['seq'] == index, 'event sequence mismatch')
        baseline, receipt = apply_event(baseline, event['input'], _replay=True)
        require(receipt == event['receipt'], 'event receipt does not replay')
    require(baseline == state, 'session state does not match its event history')
    return {'valid': True, 'revision': state['revision'], 'episodes': len(state['episodes'])}


def select(state):
    if state['phase'] != 'ready':
        return {'candidates': [], 'reason': 'rest_or_resume_current_episode', 'phase': state['phase']}
    used = {e['episode_id'] for e in state['episodes']}
    evidence = [x for ep in state['episodes'] for x in ep['evidence'] if not x.get('retracted')]
    candidates = []
    weights = {'high': 3, 'medium': 2, 'low': 1}
    for spec in state['deck']['episodes']:
        if spec.get('availability', 'active') != 'active':
            continue
        if spec['id'] in used or state['focus'] and not set(spec['concepts']) & set(state['focus']):
            continue
        targets = {(r['concept_id'], r['dimension']) for r in spec['rubric']}
        seen = {(x['concept_id'], x['dimension']) for x in evidence if x['support'] == 'independent' and x['result'] != 'unverified'}
        uncovered = targets - seen
        priority = sum(weights[state['graph']['nodes'][k]['concept']['importance']] for k, _ in uncovered)
        candidates.append({'episode_id': spec['id'], 'title': spec['title'], 'format': spec['format'],
                           'priority': priority, 'reason': '目标范围内尚缺直接证据的理解维度；确定性覆盖启发式，非信息增益。'})
    candidates.sort(key=lambda x: (-x['priority'], x['episode_id']))
    return {'candidates': candidates[:5], 'reason': 'available' if candidates else 'no_reviewed_episode_in_scope'}


def status(state):
    pending = None
    if state['active_episode'] is not None:
        ep = current(state)
        spec = episode_spec(state, ep['episode_id'])
        pending = {'episode_id': ep['episode_id'], 'opening': spec['opening'],
                   'last_turn': ep['turns'][-1] if ep['turns'] else None,
                   'evidence': ep['evidence'], 'user_turns': ep['user_turns']}
    # A closed block with no rating is work a host still owes; naming it here lets a host
    # see it *before* it obeys 'ready' and opens the next block (#4567). Computed, never
    # stored, so no saved receipt changes.
    unrated = [e['episode_id'] for e in state['episodes']
               if e['status'] == 'closed' and 'self_rating' not in e]
    return {'phase': state['phase'], 'revision': state['revision'], 'goal': state['goal'],
            'pending': pending, 'completed_episodes': sum(e['status'] == 'closed' for e in state['episodes']),
            'unrated_closed': unrated, 'budget': state['budget'], 'next': select(state)}


def card_basis(records):
    """'never_probed' / 'mentioned_only' / 'judged' — see .scratch/1042-basis-three-state.

    A record whose result is still 'unverified' is a mention, not an observation:
    the user brought the concept up but nothing about it was judged. Treating any
    record as proof of observation was the error in parent #1036's NC-a (a
    prerequisite mentioned once, with quote='', was reported as 'no gap observed').
    Judgement state is decided by `result`, never by whether `quote` is non-empty:
    a non-empty quote only shows the user's words were quoted.
    """
    if not records:
        return 'never_probed'
    if not any(r['result'] != 'unverified' for r in records):
        return 'mentioned_only'
    return 'judged'


PREREQ_ACTION = {
    'never_probed': '本轮未验证此前置；要判断得先验证',
    'mentioned_only': '本轮被提到过，但没有足够内容判断；还不能说这一处没有缺口',
    'judged_no_gap': '本次没有观察到缺口；可作为接下来核对的前置',
}


GAP_STATUSES = ('misconception_observed', 'partial_evidence', 'conflicting', 'mixed_profile')

# Who has to do the review is a property of the situation (declared on the
# concept in the deck), never something read off the evidence wording. #1055
# showed the engine had no field at all for this layer: every suggestion said
# what to verify and nothing said who may verify it, so "self-check counts as
# review" could not even be contradicted. Empty for decks that do not declare
# it, which keeps every real state's report unchanged.
REVIEW_CONSTRAINT = {
    'independent': ('executor_must_be_independent',
                    '这一项须由拿不到第一遍记录的人做；自己再过一遍清单不算复核'),
    'operator': ('executor_is_operator',
                 '这一项目前由你本人核对；自己过一遍清单不等同于独立复核'),
}


def constraint_for(state, cards, cid):
    """Constraint code for a next step, or None. Data-declared, gated on an observed gap."""
    if cards[cid]['status'] not in GAP_STATUSES:
        return None
    declared = state['graph']['nodes'][cid]['concept'].get('review_executor')
    entry = REVIEW_CONSTRAINT.get(declared)
    return entry[0] if entry else None


def constraint_text(code):
    """User-readable sentence for a constraint code; empty string when there is none."""
    for value, text in REVIEW_CONSTRAINT.values():
        if value == code:
            return text
    return ''


def prereq_step(cards, cid):
    """Render the next-step action from the basis field, never from the string."""
    basis = cards[cid]['basis']
    key = 'judged_no_gap' if basis == 'judged' else basis
    return key, PREREQ_ACTION[key]


def report_data(state):
    cards = {}
    for cid, item in state['graph']['nodes'].items():
        records = [dict(x, episode_id=ep['episode_id']) for ep in state['episodes'] for x in ep['evidence']
                   if x['concept_id'] == cid and not x.get('retracted')]
        independent = [r for r in records if r['support'] in ('independent', 'transfer_after_reveal') and r['result'] != 'unverified']
        results = {r['result'] for r in independent}
        by_dimension = {d: {r['result'] for r in independent if r['dimension'] == d} for d in DIMS}
        conflict = any('misconception' in rs and ('supported' in rs or 'partial' in rs) for rs in by_dimension.values())
        label = 'conflicting' if conflict else ('mixed_profile' if 'misconception' in results and ('supported' in results or 'partial' in results) else (
                'misconception_observed' if 'misconception' in results else
                'partial_evidence' if 'partial' in results else
                'supported_in_context' if 'supported' in results else
                'assisted_only' if any(r['result'] != 'unverified' for r in records) else 'unverified'))
        cards[cid] = {'name': item['concept']['name'], 'status': label, 'evidence': records,
                      'basis': card_basis(records),
                      'dimensions': {d: sorted(rs) for d, rs in by_dimension.items()},
                      'source': item['concept'].get('source', {}), 'requires': item['concept']['requires']}
    gaps = [cid for cid, c in cards.items() if c['status'] in GAP_STATUSES]
    safe_nodes = copy.deepcopy(state['graph']['nodes'])
    for edge in state['graph'].get('dependency_exclusions', []):
        node = safe_nodes.get(edge['node'])
        if node and edge['requires'] in node['concept']['requires']:
            node['concept']['requires'].remove(edge['requires'])
    ordered = topology(safe_nodes)
    # Topological hints are suggestions, never proof of prerequisite mastery.
    suggestions = [{'concept_id': cid, 'action': '先核对矛盾证据' if cards[cid]['status'] == 'conflicting' else '验证或补足本次观察到的缺口',
                    'basis': 'observed_gap',
                    'constraint': constraint_for(state, cards, cid),
                    'prerequisites_to_check': [p for p in safe_nodes[cid]['concept']['requires'] if cards[p]['status'] != 'supported_in_context']}
                   for cid in ordered if cid in gaps][:5]
    # No observed gap: still offer next places to look, derived only from the
    # dependency graph and the evidence actually shown. Suggestions, not mastery.
    if not suggestions:
        weights = {'high': 3, 'medium': 2, 'low': 1}
        picked = []
        touched = [cid for cid, card in cards.items()
                   if card['status'] in ('supported_in_context', 'assisted_only')]
        for cid in touched:
            for p in safe_nodes[cid]['concept']['requires']:
                if cards[p]['status'] == 'unverified' and p not in picked:
                    picked.append(p)
        picked.sort(key=lambda p: (-weights.get(safe_nodes[p]['concept'].get('importance'), 0), p))
        steps = []
        for p in picked[:3]:
            basis, action = prereq_step(cards, p)
            steps.append({'concept_id': p, 'action': action, 'basis': basis,
                          'constraint': constraint_for(state, cards, p),
                          'prerequisites_to_check': []})
        suggestions = steps
    return {'goal': state['goal'], 'phase': state['phase'], 'graph_hash': state['graph']['hash'],
            'coverage': {'graph_nodes': len(cards), 'available_episode_nodes': len({k for ep in state['deck']['episodes'] if ep.get('availability', 'active') == 'active' for k in ep['concepts']}), 'observed_nodes': sum(bool(c['evidence']) for c in cards.values())},
            'cards': cards, 'next_steps': suggestions, 'episodes': state['episodes'],
            'limits': ['局部情境证据不代表全域掌握；未测到保留未知。',
                       '来源支持程度与先修边仍有待审计；图内依赖不推断个人能力。',
                       '口述消息间隔不作为思考速度；推导与回忆不能仅凭文本可靠区分。',
                       '揭晓后本回合关闭；提示后证据单列，不能冒充首次独立表现。']}


def render_report(state, synthesis=None):
    data = report_data(state)
    labels = {'supported_in_context': '本情境有独立证据', 'partial_evidence': '有待补足的理解',
              'misconception_observed': '观察到具体误解', 'conflicting': '同维度证据存在矛盾，待核对', 'mixed_profile': '各维度表现不同，见证据',
              'assisted_only': '目前只有提示后证据', 'unverified': '尚未验证'}
    dim_labels = {'mechanism': '机制', 'application': '运用', 'boundary': '适用范围'}
    result_labels = {'supported': '有依据', 'partial': '还差一点', 'misconception': '有具体反证', 'unverified': '暂不判断'}
    support_labels = {'independent': '独立表达', 'hinted': '提示后表达', 'transfer_after_reveal': '先前揭晓后的换情境表现'}
    rating_labels = {'can_explain': '能讲清', 'unsure': '不太确定', 'cannot': '讲不清'}
    lines = ['# 这次聊清楚了什么', '', '目标：' + data['goal'], '',
             '这是局部知识地图。可以停在这里；没有总分，也不要求一次测完整张图。', '',
             '知识图有 ' + str(data['coverage']['graph_nodes']) + ' 个概念，当前短回合包涉及其中 ' + str(data['coverage']['available_episode_nodes']) + ' 个，本次留下证据的有 ' + str(data['coverage']['observed_nodes']) + ' 个。没有覆盖的地方保持未知。', '',
             '图版本：' + data['graph_hash'][:12], '']
    if synthesis:
        lines += ['## 这一块到哪一步（宿主归纳）', '', synthesis.strip(), '',
                  '这段是宿主按证据归纳的结论，不是引擎算出的分数；逐条依据在下面。', '']
    close_labels = {'sufficient': '这一处已有足够依据', 'reveal': '按你的意思看解释', 'user_reveal': '按你的意思看解释', 'stop': '本次先结束', 'skip': '这一处先放下', 'ambiguous': '题目有歧义，暂停判断'}
    for ep in state['episodes']:
        spec = episode_spec(state, ep['episode_id'])
        lines += ['## ' + spec['title'], '']
        rating = ep.get('self_rating')
        if rating:
            lines += ['你的自评：' + rating_labels[rating['value']], '']
            # When the rating was given is part of what it means (#3254). Both stamps
            # print; a rating recorded before this field existed claims neither.
            if rating.get('after_reveal'):
                lines += ['已在看到解释之后补填，作为回顾而非预估。', '']
            elif rating.get('after_close'):
                lines += ['本局结束时补填；此时还没看到这一处的解释。', '']
            if ep['status'] == 'closed':
                accepted = [x for x in ep['evidence'] if not x.get('retracted')
                            and x['support'] == 'independent' and x['result'] != 'unverified']
                if rating['value'] == 'can_explain' and not accepted:
                    lines += ['本轮还没有形成独立依据；两者不一致时，可以换一处再看。', '']
                elif rating['value'] in ('unsure', 'cannot') and accepted:
                    lines += ['本轮已出现独立依据；这一处可能比你开头的估计更有把握。', '']
        if ep['evidence'] and all(x.get('retracted') for x in ep['evidence']):
            lines += ['本回合原判断已撤回，原小结不再作为能力结论。', '', '；'.join(x['retracted'] for x in ep['evidence']), '']
            continue
        if ep['status'] == 'closed':
            lines += [close_labels.get(ep.get('reason'), '这一处已结束') + '。', '', ep.get('summary') or '下面是这一处的解释。', '', '解释：' + ep['resolution']['answer'],
                      '', ep['resolution']['why'], '', '适用范围：' + ep['resolution']['limits'], '']
        else:
            lines += ['已暂停或尚在探索；恢复时继续原话题，也可以直接看解释。',
                      '后台建议休息，当前请求仍可处理。' if ep.get('budget_paused') else '答案先留着，未把暂停当作放弃。', '']
    # A card whose records are all 'unverified' was only mentioned; it must not
    # sit under a heading that claims an observation (parent #1036's second
    # instance). See .scratch/1042-basis-three-state/CRITERIA.md §5.
    mentioned = [(cid, card) for cid, card in data['cards'].items() if card['basis'] == 'mentioned_only']
    lines += ['## 有依据的观察', '']
    for cid, card in data['cards'].items():
        if card['basis'] != 'judged':
            continue
        thin_note = '（来源置信低；本条已有判断）' if (card['source'].get('confidence') == 'low'
                                                   or card['source'].get('type') == 'model') else ''
        lines += ['### ' + card['name'] + ' · ' + labels[card['status']] + thin_note, '']
        lines += ['；'.join(dim_labels[d] + '：' + ('、'.join(result_labels[r] for r in card['dimensions'][d]) if card['dimensions'][d] else '本轮未验证') for d in DIMS), '']
        for e in card['evidence']:
            lines += ['- ' + dim_labels[e['dimension']] + ' / ' + result_labels[e['result']] + ' / ' + support_labels[e['support']] +
                      '（' + e['episode_id'] + '，原答 ' + e['answer_id'] + '）：' + e['reason']]
            if e['quote']:
                lines += ['', '> ' + e['quote'].replace('\n', '\n> '), '']
    if mentioned:
        lines += ['', '## 只被提到、还没有判断', '',
                  '这里的概念在对话里出现过，但没有任何一条判定证据；提到不等于观察过。', '']
        for cid, card in mentioned:
            dims = '；'.join(dim_labels[d] + '：' + ('、'.join(result_labels[r] for r in card['dimensions'][d]) if card['dimensions'][d] else '未判定') for d in DIMS)
            lines += ['### ' + card['name'] + ' · ' + dims, '']
            for e in card['evidence']:
                lines += ['- ' + dim_labels[e['dimension']] + ' / ' + result_labels[e['result']] + ' / ' + support_labels[e['support']] +
                          '（' + e['episode_id'] + '，原答 ' + e['answer_id'] + '）：' + e['reason']]
                if e['quote']:
                    lines += ['', '> ' + e['quote'].replace('\n', '\n> '), '']
    unknown = [c['name'] for c in data['cards'].values() if c['status'] == 'unverified']
    lines += ['', '尚未验证的概念有 ' + str(len(unknown)) + ' 个；以下只列各部分的范围，不把空白当缺点。', '', '| 范围 | 留下证据 | 尚未验证 |', '|---|---:|---:|']
    clusters = {}
    for cid, node in state['graph']['nodes'].items():
        cluster = node['concept'].get('cluster', '其他')
        counts = clusters.setdefault(cluster, [0, 0])
        counts[0] += bool(data['cards'][cid]['evidence'])
        counts[1] += data['cards'][cid]['status'] == 'unverified'
    lines += ['| ' + c + ' | ' + str(n[0]) + ' | ' + str(n[1]) + ' |' for c, n in sorted(clusters.items())]
    lines += ['', '逐节点记录保存在本次会话状态文件中；这里不展开未测名称清单。', '', '## 接下来值得核对的少数事项', '']
    for step in data['next_steps']:
        lines += ['- ' + data['cards'][step['concept_id']]['name'] + '：' + step['action'] +
                  ('；资料建议的前置（依赖仍待核实）：' + '、'.join(data['cards'][p]['name'] for p in step['prerequisites_to_check']) if step['prerequisites_to_check'] else '') +
                  ('；' + constraint_text(step.get('constraint')) if step.get('constraint') else '')]
    if not data['next_steps']:
        lines += ['本次没有足够证据指定补课项，保留未知即可。']
    lines += ['', '## 结论的边界', ''] + ['- ' + x for x in data['limits']]
    # 'Source thin' means: low-confidence source AND not yet judged. A concept that
    # already has a verdict must not sit here, or "never probed" and "probed, gap
    # found" look identical in the same list (parent #1090). Its low confidence is
    # still visible on its own card, marked there instead.
    thin = [c['name'] for c in data['cards'].values()
            if (c['source'].get('confidence') == 'low' or c['source'].get('type') == 'model')
            and c['basis'] == 'never_probed']
    lines += ['', '图中来源较薄：' + ('、'.join(thin) if thin else '当前包未标记低置信条目；这不构成完整性证明。'), '']
    return '\n'.join(lines)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init', help='Start a short block; never overwrite an existing state')
    init.add_argument('--graph')
    init.add_argument('--episodes', required=True)
    init.add_argument('--out', required=True)
    init.add_argument('--goal', required=True)
    init.add_argument('--focus', action='append', default=[])
    init.add_argument('--max-turns', type=int, default=6)
    init.add_argument('--max-episodes', type=int, default=2)
    for name in ('pick', 'status', 'apply', 'validate', 'report', 'report-data'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--state', required=True)
        if name == 'apply':
            cmd.add_argument('--event-file', required=True, help='UTF-8 JSON object with unique id and type')
            cmd.add_argument('--expected-revision', type=int)
        if name == 'report':
            cmd.add_argument('--out', required=True)
            cmd.add_argument('--synthesis', help='host-written synthesis markdown inserted at the top')
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            with locked(args.out):
                require(not Path(args.out).exists(), 'state already exists; resume it or choose another path')
                state = initialize(args.episodes, args.graph, args.goal, args.focus, args.max_turns, args.max_episodes)
                write_json(args.out, state)
                result = status(state)
        elif args.command == 'apply':
            with locked(args.state):
                state = read_json(args.state)
                validate(state)
                state, result = apply_event(state, read_json(args.event_file), args.expected_revision)
                write_json(args.state, state)
        else:
            state = read_json(args.state)
            validate(state)
            if args.command == 'report':
                require(Path(args.out).resolve() != Path(args.state).resolve(), 'report path must differ from state')
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                synthesis = Path(args.synthesis).read_text(encoding='utf-8') if args.synthesis else None
                Path(args.out).write_text(render_report(state, synthesis), encoding='utf-8')
                result = {'report': args.out, 'revision': state['revision']}
            else:
                result = {'pick': select, 'status': status, 'validate': validate, 'report-data': report_data}[args.command](state)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print('error: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

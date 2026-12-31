#!/usr/bin/env python3
"""Reproducible action-sequence checks; no model calls or real user sessions.

Run: python engine/test_session_sequences.py
Fixed seeds explore interruptions, requests, judgments, closure and continuation.
This checks state/provenance invariants, not diagnostic accuracy or human comfort.
"""
import copy
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session as engine


SEEDS = (7, 19, 43, 71, 103, 211, 307, 509)
STEPS = 45


def make_package():
    concept = {'id': 'evidence', 'name': 'Evidence interpretation',
               'cluster': 'fixture', 'importance': 'high', 'requires': [],
               'source': {'type': 'fixture', 'confidence': 'low'}}
    episode = {
        'title': 'Investigate a delayed notification', 'format': 'thought_experiment',
        'concepts': ['evidence'],
        'opening': 'A notification appears late. You can inspect its timeline or discuss a hypothesis. What would help?',
        'world': {'facts': {'setting': 'A fictional timeline; no external resources.'},
                  'observations': [
                      {'id': 'timeline', 'requests': ['show the timeline'],
                       'text': 'The request arrives before the queue resumes.',
                       'kind': 'observation', 'reveals': False},
                      {'id': 'calculation', 'requests': ['calculate the delay'],
                       'text': 'The interval is eight seconds.',
                       'kind': 'calculation', 'reveals': False},
                      {'id': 'hint', 'requests': ['give me a hint'],
                       'text': 'Compare waiting time with processing time.',
                       'kind': 'hint', 'reveals': True}]},
        'rubric': [{'concept_id': 'evidence', 'dimension': 'mechanism',
                    'criterion': 'Distinguish an observation from its explanation.',
                    'acceptable_alternatives': ['An equivalent causal account.']}],
        'resolution': {'answer': 'The timeline supports queue waiting.',
                       'why': 'Processing begins after the queue resumes.',
                       'limits': 'Only the fictional timeline is established.'},
        'source_refs': ['fixture: synthetic action-sequence test only']}
    episodes = [dict(copy.deepcopy(episode), id='case%d' % i) for i in range(8)]
    return {'version': 1, 'domain': 'synthetic-sequences',
            'concepts': [concept], 'episodes': episodes}


class SequenceChecks(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(prefix='mirror-sequences-')
        self.addCleanup(self.workspace.cleanup)
        self.package_path = Path(self.workspace.name) / 'package.json'
        engine.write_json(self.package_path, make_package())
        self.accepted = 0
        self.rejected = 0

    def check_action(self, state, event):
        before = copy.deepcopy(state)
        try:
            updated, receipt = engine.apply_event(state, event)
        except ValueError:
            self.assertEqual(state, before, 'Rejected action modified the original state')
            self.rejected += 1
            return state
        self.assertEqual(state, before, 'Accepted action modified the original state in place')
        # Serialization uses the same sorted-key UTF-8 contract as persisted state.
        restored = json.loads(json.dumps(updated, ensure_ascii=False, sort_keys=True))
        self.assertTrue(engine.validate(restored)['valid'])
        self.assertEqual(restored, updated)
        # A retry after another revision must return its original receipt, without
        # duplicating a user turn, hint, judgment, closure or continuation request.
        replayed, duplicate_receipt = engine.apply_event(restored, event, expected_revision=0)
        self.assertEqual(replayed, restored)
        self.assertEqual(duplicate_receipt, receipt)
        self.accepted += 1
        return restored

    def test_fixed_seed_interrupted_conversations(self):
        per_seed = []
        visited = set()
        for seed in SEEDS:
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                state = engine.initialize(self.package_path, goal='Explore without pressure',
                                          max_turns=2, max_episodes=1)
                # One representative path is guaranteed before mixed interruptions:
                # investigate -> normal observation -> reasoning -> evidence ->
                # reveal -> explicitly continue in the same accumulated session.
                warmup = [
                    {'type': 'open', 'episode_id': 'case0'},
                    {'type': 'answer', 'text': 'Show the timeline.', 'intent': 'inspect'},
                    {'type': 'observe', 'observation_id': 'timeline', 'request_id': 's%d-w1' % seed},
                    {'type': 'answer', 'text': 'The request waited in the queue.'},
                    {'type': 'evidence', 'answer_id': 's%d-w3' % seed,
                     'concept_id': 'evidence', 'dimension': 'mechanism',
                     'result': 'supported', 'quote': 'waited in the queue',
                     'reason': 'Relates the visible timeline to waiting.'},
                    {'type': 'close', 'reason': 'sufficient'},
                    {'type': 'extend', 'text': 'I would like one more small case.', 'episodes': 1}]
                prior_accept = self.accepted
                prior_reject = self.rejected
                for index, action in enumerate(warmup):
                    action = dict(action, id='s%d-w%d' % (seed, index))
                    state = self.check_action(state, action)
                    visited.add(action['type'])
                self.assertEqual(self.accepted - prior_accept, len(warmup),
                                 'The representative conversation must remain executable')
                for index in range(STEPS):
                    kind = rng.choice(('open', 'answer', 'observe', 'prompt', 'close',
                                       'pause', 'resume', 'extend', 'evidence', 'retract'))
                    event = {'id': 's%d-r%d' % (seed, index), 'type': kind}
                    visited.add(kind)
                    turns = [t for ep in state['episodes'] for t in ep['turns']]
                    answers = [t for t in turns if t.get('intent') == 'answer']
                    evidence = [e for ep in state['episodes'] for e in ep['evidence']]
                    pending = (state['episodes'][state['active_episode']]['turns']
                               if state['active_episode'] is not None else [])
                    if kind == 'open':
                        event['episode_id'] = 'case%d' % rng.randrange(8)
                    elif kind == 'answer':
                        intent = rng.choice(('answer', 'inspect', 'calculate', 'hint',
                                             'clarify', 'pause', 'reveal', 'stop', 'skip'))
                        event.update(text='The request waited in the queue.', intent=intent)
                    elif kind == 'observe':
                        event.update(request_id=pending[-1]['id'] if pending else 'missing',
                                     observation_id=rng.choice(('timeline', 'calculation', 'hint', 'unknown')))
                    elif kind == 'prompt':
                        event.update(purpose=rng.choice(('clarify', 'probe', 'hint')),
                                     text='What would distinguish those possibilities?')
                    elif kind == 'close':
                        event['reason'] = rng.choice(('sufficient', 'ambiguous', 'skip'))
                    elif kind == 'extend':
                        event.update(text='Continue a little.', episodes=rng.choice((1, 2)))
                    elif kind == 'evidence':
                        event.update(answer_id=rng.choice(answers)['id'] if answers else 'missing',
                                     concept_id='evidence', dimension='mechanism',
                                     result=rng.choice(('supported', 'partial', 'unverified')),
                                     quote='waited in the queue', reason='Sequence fixture judgment.')
                    elif kind == 'retract':
                        event.update(evidence_id=rng.choice(evidence)['id'] if evidence else 'missing',
                                     reason='Recheck the scope of this observation.')
                    state = self.check_action(state, event)
                # Exercise the actual disk format after a complete action sequence.
                out = Path(self.workspace.name) / ('state-%d.json' % seed)
                engine.write_json(out, state)
                self.assertTrue(engine.validate(engine.read_json(out))['valid'])
                per_seed.append((seed, self.accepted - prior_accept, self.rejected - prior_reject))
        self.assertEqual(visited, {'open', 'answer', 'observe', 'prompt', 'close',
                                   'pause', 'resume', 'extend', 'evidence', 'retract'})
        self.assertGreater(self.rejected, 0, 'Invalid action order should actually be exercised')
        print('Fixed seeds:', ', '.join(map(str, SEEDS)))
        print('Random actions per seed:', STEPS)
        print('Accepted actions:', self.accepted, '(replay, serialization, retry and input immutability checked)')
        print('Rejected actions:', self.rejected, '(input immutability checked)')
        print('Per seed (seed, accepted, rejected):', per_seed)


if __name__ == '__main__':
    unittest.main(verbosity=2)

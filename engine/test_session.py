#!/usr/bin/env python3
"""Behavioral regression checks for provenance, replay, closure and data routing."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session as engine
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def package():
    concepts = [{'id': k, 'name': name, 'cluster': 'test', 'importance': 'high',
                 'requires': [], 'source': {'type': 'fixture', 'confidence': 'low'}}
                for k, name in [('z', '测试概念'), ('a', '未观察概念')]]
    return {'version': 1, 'domain': 'fixture', 'concepts': concepts,
            'episodes': [{'id': 'one', 'title': '小调查', 'format': 'thought_experiment',
                          'concepts': ['z'], 'opening': '你想先看什么资料？',
                          'world': {'facts': {'setting': '这是一个虚构的小实验。'}, 'observations': [
                              {'id': 'code', 'requests': ['看看代码'], 'text': 'a = b + c', 'kind': 'observation', 'reveals': False},
                              {'id': 'number', 'requests': ['帮我算一下'], 'text': '按你给的式子计算，结果为 8。', 'kind': 'calculation', 'reveals': False},
                              {'id': 'hint', 'requests': ['给个提示'], 'text': '可以看看相加项。', 'kind': 'hint', 'reveals': True}]},
                          'rubric': [{'concept_id': 'z', 'dimension': 'mechanism', 'criterion': '说明关系', 'acceptable_alternatives': ['等价推理']}],
                          'resolution': {'answer': '关系是相加。', 'why': 'a 来自 b 和 c。', 'limits': '仅适用当前设定。'},
                          'source_refs': ['fixture: fabricated test only']}]}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'deck.json'
        engine.write_json(self.path, package())
        self.state = engine.initialize(self.path, goal='轻松地看看', max_episodes=1)
        self.counter = 0

    def event(self, kind, **values):
        self.counter += 1
        obj = {'id': 'e%d' % self.counter, 'type': kind, **values}
        self.state, receipt = engine.apply_event(self.state, obj)
        return obj, receipt

    def open(self):
        return self.event('open', episode_id='one')

    def answer(self, text='我会把两个输入相加', **kwargs):
        return self.event('answer', text=text, **kwargs)[0]['id']

    def evidence(self, aid, **kwargs):
        return self.event('evidence', answer_id=aid, concept_id='z', dimension='mechanism',
                          result='supported', quote='两个输入相加', reason='表达了关系', **kwargs)

    def cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / 'session.py'), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8',
                              env={**__import__('os').environ, 'PYTHONIOENCODING': 'utf-8'})

    def test_save_reload_hash_order_and_replay(self):
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        out = Path(self.temp.name) / 'state.json'
        engine.write_json(out, self.state)
        restored = engine.read_json(out)
        self.assertTrue(engine.validate(restored)['valid'])
        self.assertEqual(restored, self.state)
        self.assertIn('我会把两个输入相加', restored['episodes'][0]['turns'][0]['text'])

    def test_repeated_event_id_is_noop_even_stale_revision(self):
        ev, receipt = self.open()
        state, again = engine.apply_event(self.state, ev, expected_revision=0)
        self.assertEqual(state, self.state)
        self.assertEqual(receipt, again)
        with self.assertRaisesRegex(ValueError, 'reused'):
            engine.apply_event(self.state, dict(ev, episode_id='other'))

    def test_revision_conflict_preserves_original(self):
        self.open()
        before = copy.deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, 'revision conflict'):
            engine.apply_event(self.state, {'id': 'new', 'type': 'answer', 'text': 'something'}, expected_revision=0)
        self.assertEqual(self.state, before)

    def test_standalone_give_up_reveals_immediately_without_negative_label(self):
        self.open()
        _, receipt = self.event('answer', text='我不知道。')
        self.assertIn('resolution', receipt)
        self.assertEqual('complete', self.state['phase'])
        self.assertEqual('unverified', engine.report_data(self.state)['cards']['z']['status'])
        with self.assertRaisesRegex(ValueError, 'no active'):
            self.event('prompt', text='再想想？', purpose='probe')

    def test_historical_pause_after_completion_replays(self):
        self.open()
        self.answer('告诉我吧')
        state, _ = engine.apply_event(self.state, {'id': 'old', 'type': 'pause'}, _replay=True)
        self.assertTrue(engine.validate(state)['valid'])
        state, _ = engine.apply_event(state, {'id': 'back', 'type': 'resume'})
        self.assertEqual('complete', state['phase'])

    def test_rating_after_stop_keeps_pause_and_exhausted_resume(self):
        self.open()
        self.event('answer', text='到这里', intent='stop')
        _, receipt = self.event('self_rating', value='unsure', episode_id='one')
        self.assertEqual('rest', receipt['next_action'])
        self.assertEqual('paused', self.state['phase'])
        self.event('resume')
        self.assertEqual('complete', self.state['phase'])
        engine.validate(self.state)

    def test_completed_session_cannot_be_repaused(self):
        self.open()
        self.event('answer', text='告诉我吧')
        self.assertEqual('complete', self.state['phase'])
        revision = self.state['revision']
        with self.assertRaisesRegex(ValueError, 'session is complete'):
            self.event('pause')
        self.assertEqual(revision, self.state['revision'])
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_i_dont_know_but_reasoning_not_auto_giveup(self):
        self.open()
        self.answer('我不知道名字，但我会把两个输入相加')
        self.assertEqual('active', self.state['phase'])

    def test_stop_also_closes_with_answer_and_can_rest(self):
        self.open()
        _, receipt = self.event('answer', text='今天先到这里吧', intent='stop')
        self.assertIn('resolution', receipt)
        self.assertEqual('paused', self.state['phase'])

    def test_pause_resume_keeps_pending_exactly(self):
        self.open()
        aid = self.answer()
        self.event('pause')
        self.assertEqual(engine.status(self.state)['pending']['last_turn']['id'], aid)
        self.event('resume')
        self.assertEqual('active', self.state['phase'])
        self.assertEqual(len(self.state['episodes']), 1)
        self.evidence(aid)
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_turn_budget_pauses_without_unrequested_reveal(self):
        self.state['budget']['max_turns'] = 1
        self.state['initial_budget']['max_turns'] = 1
        self.open()
        _, receipt = self.event('answer', text='先说一点')
        self.assertNotIn('resolution', receipt)
        self.assertEqual('paused', self.state['phase'])
        self.event('resume')
        _, receipt = self.event('answer', text='告诉我吧')
        self.assertIn('resolution', receipt)

    def test_cannot_guess_ability_from_clarification_or_request(self):
        self.open()
        aid = self.answer('什么意思呀', intent='clarify')
        with self.assertRaisesRegex(ValueError, 'not ability evidence'):
            self.evidence(aid)

    def test_fake_quote_or_question_quote_rejected(self):
        self.open()
        aid = self.answer()
        for quote in ('a = b + c', '你想先看什么资料？', '假的原话'):
            with self.subTest(quote=quote), self.assertRaisesRegex(ValueError, 'exact substring'):
                self.event('evidence', answer_id=aid, concept_id='z', dimension='mechanism',
                           result='supported', quote=quote, reason='test')

    def test_only_actual_node_and_task_dimension_get_evidence(self):
        self.open()
        aid = self.answer()
        for cid, dim in [('a', 'mechanism'), ('z', 'boundary')]:
            with self.assertRaises(ValueError):
                self.event('evidence', answer_id=aid, concept_id=cid, dimension=dim,
                           result='supported', quote='相加', reason='test')
        self.evidence(aid)
        self.assertEqual('unverified', engine.report_data(self.state)['cards']['a']['status'])

    def test_observations_require_the_actual_pending_request(self):
        self.open()
        aid = self.answer('我想看代码', intent='inspect')
        with self.assertRaisesRegex(ValueError, 'pending user request'):
            self.event('observe', observation_id='code', request_id='wrong')
        _, result = self.event('observe', observation_id='code', request_id=aid)
        self.assertEqual('a = b + c', result['message'])
        with self.assertRaisesRegex(ValueError, 'wait for a user'):
            self.event('observe', observation_id='code', request_id=aid)

    def test_unknown_observation_stays_unknown(self):
        self.open()
        aid = self.answer('我想看另一个结果', intent='inspect')
        _, result = self.event('observe', observation_id='unknown', request_id=aid)
        self.assertIn('没有设定', result['message'])
        self.assertFalse(self.state['episodes'][0]['turns'][-1]['reveals'])

    def test_calculation_does_not_masquerade_as_hint(self):
        self.open()
        aid = self.answer('请帮我计算', intent='calculate')
        self.event('observe', observation_id='number', request_id=aid)
        aid = self.answer()
        _, receipt = self.evidence(aid)
        self.assertEqual('independent', receipt['accepted']['support'])

    def test_hint_followed_by_answer_cannot_be_independent(self):
        self.open()
        aid = self.answer('给点提示', intent='hint')
        self.event('observe', observation_id='hint', request_id=aid)
        aid = self.answer()
        _, receipt = self.evidence(aid)
        self.assertEqual('hinted', receipt['accepted']['support'])
        self.assertEqual('assisted_only', engine.report_data(self.state)['cards']['z']['status'])

    def test_retroactive_judgment_keeps_pre_hint_provenance(self):
        self.open()
        first = self.answer()
        self.event('prompt', text='看看相加项', purpose='hint')
        self.answer()
        _, receipt = self.evidence(first)
        self.assertEqual('independent', receipt['accepted']['support'])

    def test_post_reveal_answer_rejected_and_old_evidence_kept(self):
        self.open()
        aid = self.answer()
        self.event('close', reason='user_reveal')
        self.evidence(aid)
        with self.assertRaisesRegex(ValueError, 'no active'):
            self.answer()
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_duplicate_evidence_rejected_retraction_supported(self):
        self.open()
        aid = self.answer()
        evidence, _ = self.evidence(aid)
        with self.assertRaisesRegex(ValueError, 'duplicate evidence'):
            self.evidence(aid)
        self.event('retract', evidence_id=evidence['id'], reason='重新核查')
        self.evidence(aid)
        self.assertEqual(1, len(engine.report_data(self.state)['cards']['z']['evidence']))

    def test_conflicting_evidence_not_collapsed_to_mastery(self):
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('prompt', text='条件变了呢？', purpose='probe')
        aid = self.answer('不管什么输入都不用相加')
        self.event('evidence', answer_id=aid, concept_id='z', dimension='mechanism',
                   result='misconception', quote='不用相加', reason='与前述相矛盾')
        self.assertEqual('conflicting', engine.report_data(self.state)['cards']['z']['status'])

    def test_no_scenario_fallback_and_no_repeat(self):
        self.assertEqual('one', engine.select(self.state)['candidates'][0]['episode_id'])
        self.open()
        self.event('answer', text='告诉我吧')
        self.assertEqual([], engine.select(self.state)['candidates'])

    def test_report_has_scope_evidence_and_unknown(self):
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        report = engine.render_report(self.state)
        self.assertIn('两个输入相加', report)
        self.assertIn('尚未验证的概念有 1 个', report)
        self.assertIn('解释：', report)
        self.assertNotIn('p_mastery', report)

    def test_optional_self_rating_is_saved_once_and_compared(self):
        self.open()
        with self.assertRaisesRegex(ValueError, 'invalid self rating'):
            self.event('self_rating', value='maybe')
        _, receipt = self.event('self_rating', value='unsure', text='不太确定')
        self.assertEqual('unsure', receipt['self_rating']['value'])
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            self.event('self_rating', value='unsure')
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        report = engine.render_report(self.state)
        self.assertIn('你的自评：不太确定', report)
        self.assertIn('可能比你开头的估计更有把握', report)

    def test_report_suggests_prerequisites_when_no_gap(self):
        self.state['graph']['nodes']['z']['concept']['requires'] = ['a']
        self.state['graph']['hash'] = engine.digest(self.state['graph']['nodes'])
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        data = engine.report_data(self.state)
        self.assertEqual(['a'], [s['concept_id'] for s in data['next_steps']])
        # 'a' was never touched: it has no evidence at all. Saying "no gap
        # observed" about it claims an observation nobody made (#1036), so the
        # untouched branch must say to verify first and must not claim no gap.
        action = data['next_steps'][0]['action']
        self.assertIn('先验证', action)
        self.assertNotIn('没有观察到缺口', action)
        report = engine.render_report(self.state)
        self.assertNotIn('没有观察到缺口', report)

    def test_prerequisite_with_unverified_evidence_still_says_no_gap(self):
        # REVERSAL: this replaces the old assertion
        # `test_prerequisite_with_unverified_evidence_still_says_no_gap`, which
        # pinned the opposite. Parent #1036's NC-a was withdrawn: it treated
        # "a record exists" as "the concept was observed". A record whose result
        # is 'unverified' (here with quote='') means the user mentioned the
        # concept and nothing about it was judged, so claiming "no gap observed"
        # asserts an observation nobody made. This is the reversal, not a new
        # preference. See .scratch/1042-basis-three-state/CRITERIA.md.
        self.state['graph']['nodes']['z']['concept']['requires'] = ['a']
        self.state['graph']['hash'] = engine.digest(self.state['graph']['nodes'])
        self.state['deck']['episodes'][0]['concepts'] = ['z', 'a']
        self.state['deck']['episodes'][0]['rubric'].append(
            {'concept_id': 'a', 'dimension': 'mechanism', 'criterion': '说明关系',
             'acceptable_alternatives': ['等价推理']})
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('evidence', answer_id=aid, concept_id='a', dimension='mechanism',
                   result='unverified', quote='', reason='提到了但没有展开')
        self.event('close', reason='sufficient')
        data = engine.report_data(self.state)
        step = [s for s in data['next_steps'] if s['concept_id'] == 'a'][0]
        self.assertEqual('mentioned_only', step['basis'])
        self.assertIn('被提到过，但没有足够内容判断', step['action'])
        self.assertNotIn('没有观察到缺口', step['action'])
        # It must not regress into 'verify first' either: that erases what the
        # user did say.
        self.assertNotIn('先验证', step['action'])
        report = engine.render_report(self.state)
        self.assertNotIn('没有观察到缺口', report)
        self.assertIn('只被提到、还没有判断', report)
        self.assertNotIn('### 机制 · 尚未验证', report.split('## 只被提到、还没有判断')[0].split('## 有依据的观察')[-1])

    def test_supported_prerequisite_still_says_no_gap(self):
        # Measured, not assumed: the candidate filter upstream only picks
        # prerequisites whose status is 'unverified', so a prerequisite with a
        # real 'supported' judgement never reaches next_steps. That makes
        # basis='judged_no_gap' unreachable through this branch, i.e. the third
        # state of #1042 cannot currently fire. Recorded as a finding rather than
        # papered over; the assertion below pins the measured behaviour so a later
        # change that makes it reachable shows up as a failing test.
        self.state['graph']['nodes']['z']['concept']['requires'] = ['a']
        self.state['graph']['hash'] = engine.digest(self.state['graph']['nodes'])
        self.state['deck']['episodes'][0]['concepts'] = ['z', 'a']
        self.state['deck']['episodes'][0]['rubric'].append(
            {'concept_id': 'a', 'dimension': 'mechanism', 'criterion': '说明关系',
             'acceptable_alternatives': ['等价推理']})
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('evidence', answer_id=aid, concept_id='a', dimension='mechanism',
                   result='supported', quote='两个输入相加',
                   reason='讲清了关系')
        self.event('close', reason='sufficient')
        data = engine.report_data(self.state)
        self.assertEqual('judged', data['cards']['a']['basis'])
        self.assertEqual('supported_in_context', data['cards']['a']['status'])
        self.assertEqual([], [s['concept_id'] for s in data['next_steps'] if s['concept_id'] == 'a'])
        # And nothing anywhere claims no-gap about a card that has a judgement
        # without a gap: the no-gap sentence must not appear at all here.
        self.assertNotIn('没有观察到缺口', engine.render_report(self.state))

    def test_tamper_is_detected_by_replay(self):
        self.open()
        self.answer()
        tampered = copy.deepcopy(self.state)
        tampered['episodes'][0]['turns'][0]['text'] = '后来改过的答案'
        with self.assertRaisesRegex(ValueError, 'history'):
            engine.validate(tampered)

    def test_snapshot_tamper_detected(self):
        self.state['deck']['episodes'][0]['opening'] = '改题'
        with self.assertRaisesRegex(ValueError, 'snapshot hash'):
            engine.validate(self.state)

    def test_init_cli_no_overwrite_and_report_no_state_clobber(self):
        out = Path(self.temp.name) / 'state.json'
        args = ['init', '--episodes', self.path, '--goal', 'test', '--out', out]
        self.assertEqual(0, self.cli(*args).returncode)
        before = out.read_bytes()
        self.assertNotEqual(0, self.cli(*args).returncode)
        self.assertEqual(before, out.read_bytes())
        self.assertNotEqual(0, self.cli('report', '--state', out, '--out', out).returncode)
        self.assertEqual(before, out.read_bytes())

    def test_cli_idempotent_rejects_bad_event_without_writing(self):
        out = Path(self.temp.name) / 'state.json'
        ev = Path(self.temp.name) / 'event.json'
        engine.write_json(out, self.state)
        engine.write_json(ev, {'id': 'open', 'type': 'open', 'episode_id': 'one'})
        self.assertEqual(0, self.cli('apply', '--state', out, '--event-file', ev).returncode)
        before = out.read_bytes()
        self.assertEqual(0, self.cli('apply', '--state', out, '--event-file', ev).returncode)
        self.assertEqual(before, out.read_bytes())
        engine.write_json(ev, {'id': 'open', 'type': 'open', 'episode_id': 'different'})
        self.assertNotEqual(0, self.cli('apply', '--state', out, '--event-file', ev).returncode)
        self.assertEqual(before, out.read_bytes())

    def test_lock_rejects_concurrent_writer(self):
        out = Path(self.temp.name) / 'state.json'
        with engine.locked(out):
            with self.assertRaisesRegex(ValueError, 'locked'):
                with engine.locked(out):
                    self.fail('second writer entered')
        self.assertFalse(Path(str(out) + '.lock').exists())


    def test_budget_does_not_reveal_when_user_only_requests_observation(self):
        self.state['budget']['max_turns'] = 1
        self.state['initial_budget']['max_turns'] = 1
        self.open()
        aid = self.answer('先看代码', intent='inspect')
        self.assertEqual('paused', self.state['phase'])
        self.assertNotIn('resolution', self.state['episodes'][0])
        self.event('resume')
        _, receipt = self.event('observe', observation_id='code', request_id=aid)
        self.assertIn('a = b', receipt['message'])

    def test_continue_block_keeps_prior_reveal_exposure(self):
        second = copy.deepcopy(self.state['deck']['episodes'][0])
        second['id'] = 'two'
        self.state['deck']['episodes'].append(second)
        self.state['deck_hash'] = engine.digest(self.state['deck'])
        self.open()
        self.event('answer', text='告诉我吧')
        self.event('extend', text='再聊一点', episodes=1)
        self.event('open', episode_id='two')
        aid = self.answer()
        _, receipt = self.evidence(aid)
        self.assertEqual('transfer_after_reveal', receipt['accepted']['support'])
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_mixed_dimensions_are_not_contradictions(self):
        self.state['deck']['episodes'][0]['rubric'].append({'concept_id': 'z', 'dimension': 'application', 'criterion': 'test', 'acceptable_alternatives': []})
        self.state['deck_hash'] = engine.digest(self.state['deck'])
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('evidence', answer_id=aid, concept_id='z', dimension='application', result='misconception', quote='两个输入相加', reason='另一个维度有误')
        self.assertEqual('mixed_profile', engine.report_data(self.state)['cards']['z']['status'])

    def test_reasoning_and_exploration_can_share_one_spoken_turn(self):
        self.open()
        aid = self.answer('我会把两个输入相加，不过先看看代码')
        self.evidence(aid)
        self.event('observe', observation_id='code', request_id=aid)
        self.assertEqual(1, len(self.state['episodes'][0]['evidence']))

    def test_default_windows_cli_utf8_emoji_after_commit(self):
        out = Path(self.temp.name) / 'state.json'
        ev = Path(self.temp.name) / 'event.json'
        self.open()
        engine.write_json(out, self.state)
        engine.write_json(ev, {'id': 'emoji', 'type': 'answer', 'text': '我觉得是两个输入相加🙂'})
        result = subprocess.run([sys.executable, str(HERE / 'session.py'), 'apply', '--state', str(out), '--event-file', str(ev)], capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr.decode('utf-8', errors='replace'))
        json.loads(result.stdout.decode('utf-8'))
        self.assertTrue(engine.validate(engine.read_json(out))['valid'])



    def test_budget_still_completes_pending_request_without_user_repeating(self):
        self.state['budget']['max_turns'] = 1
        self.state['initial_budget']['max_turns'] = 1
        self.open()
        aid = self.answer('先给我看看代码', intent='inspect')
        _, result = self.event('observe', observation_id='code', request_id=aid)
        self.assertIn('a = b', result['message'])
        self.assertEqual('paused', self.state['phase'])
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_budget_allows_evidence_and_sufficient_closure(self):
        self.state['budget']['max_turns'] = 1
        self.state['initial_budget']['max_turns'] = 1
        self.open()
        aid = self.answer()
        self.evidence(aid)
        _, result = self.event('close', reason='sufficient')
        self.assertIn('resolution', result)
        self.assertTrue(engine.validate(self.state)['valid'])

    def test_explicit_pause_protects_answer_even_after_budget(self):
        self.state['budget']['max_turns'] = 1
        self.state['initial_budget']['max_turns'] = 1
        self.open()
        aid = self.answer('先看代码', intent='inspect')
        self.event('pause')
        self.event('pause')
        with self.assertRaisesRegex(ValueError, 'paused'):
            self.event('observe', observation_id='code', request_id=aid)
        with self.assertRaisesRegex(ValueError, 'paused'):
            self.event('close', reason='user_reveal')
        self.assertNotIn('resolution', self.state['episodes'][0])



    def test_retracted_only_evidence_withdraws_old_report_conclusion(self):
        self.open()
        aid = self.answer()
        evidence, _ = self.evidence(aid)
        self.event('close', reason='sufficient', summary='RETIRED_CONCLUSION')
        self.event('retract', evidence_id=evidence['id'], reason='task was not understood')
        report = engine.render_report(self.state)
        self.assertNotIn('RETIRED_CONCLUSION', report)
        self.assertIn('task was not understood', report)
        self.assertEqual('unverified', engine.report_data(self.state)['cards']['z']['status'])

    def test_quarantined_episode_cannot_be_picked_or_opened(self):
        self.state['deck']['episodes'][0]['availability'] = 'quarantined'
        self.state['deck_hash'] = engine.digest(self.state['deck'])
        self.assertEqual([], engine.select(self.state)['candidates'])
        with self.assertRaisesRegex(ValueError, 'quarantined'):
            self.open()


    def test_late_self_rating_keeps_the_pending_answer_action(self):
        """A rating is optional and may arrive late; it must not stop the host (#3254).

        The opening asks for an optional self rating. If the host records it
        only after the user has already answered, the newest receipt used to
        say wait_for_user, so a host obeying it waited while an answer still
        needed judgement. A rating is not a user turn, so the pending action
        must be exactly what the answer itself returned.
        """
        self.open()
        _, answered = self.event('answer', text='我会把两个输入相加')
        _, rating = self.event('self_rating', value='unsure', text='不太确定')
        self.assertEqual('judge_or_close', answered['next_action'])
        self.assertEqual(answered['next_action'], rating['next_action'])
        # Control: after an assistant turn the user is still the one to speak.
        # A second rating in the same episode is refused, so use a fresh session.
        other = engine.initialize(ROOT / 'data' / 'episodes.json', ROOT / 'data' / 'concepts.yaml',
                                  goal='轻松地看看', max_episodes=2)
        other, _ = engine.apply_event(other, {'id': 'o', 'type': 'open', 'episode_id': 'attention_padding'})
        other, _ = engine.apply_event(other, {'id': 'a', 'type': 'answer', 'text': '给个提示',
                                              'intent': 'hint'})
        other, _ = engine.apply_event(other, {'id': 'p', 'type': 'prompt', 'purpose': 'hint',
                                              'text': '先看看这里最像哪一种情况。'})
        _, after_prompt = engine.apply_event(other, {'id': 'r', 'type': 'self_rating', 'value': 'unsure'})
        self.assertEqual('wait_for_user', after_prompt['next_action'])

    def test_self_rating_after_close_records_when_it_was_given(self):
        """#3254: filling the rating in after the explanation is allowed, and labelled."""
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        _, late = self.event('self_rating', value='can_explain')
        self.assertEqual({'after_close': True, 'after_reveal': True},
                         {k: late['self_rating'][k] for k in ('after_close', 'after_reveal')})
        self.assertEqual(self.state['episodes'][0]['self_rating']['after_reveal'], True)
        self.assertTrue(engine.validate(self.state)['valid'])
        self.assertIn('已在看到解释之后补填，作为回顾而非预估。', engine.render_report(self.state))
        self.assertEqual('complete', self.state['phase'])
        self.assertEqual('rest', late['next_action'])

    def test_closed_episode_without_a_delivered_explanation_is_not_after_reveal(self):
        """The stamp reads the delivered explanation, not the closure reason."""
        self.open()
        self.event('close', reason='skip')
        ep = self.state['episodes'][0]
        self.assertTrue(engine.delivered_explanation(ep))
        ep['resolution'] = dict(ep['resolution'], why='')
        self.assertFalse(engine.delivered_explanation(ep))

    def test_two_closed_episodes_need_the_rating_to_name_its_episode(self):
        """#3254: with nothing active, 'the' episode is ambiguous; name it."""
        deck = package()
        deck['episodes'].append(dict(copy.deepcopy(deck['episodes'][0]), id='two'))
        second = Path(self.temp.name) / 'deck2.json'
        engine.write_json(second, deck)
        self.state = engine.initialize(second, goal='轻松地看看', max_episodes=2)
        self.open()
        self.event('close', reason='skip')
        self.event('open', episode_id='two')
        self.event('close', reason='skip')
        with self.assertRaisesRegex(ValueError, 'name the episode'):
            self.event('self_rating', value='unsure')
        _, named = self.event('self_rating', value='unsure', episode_id='one')
        self.assertTrue(named['self_rating']['after_reveal'])
        self.assertEqual('rest', named['next_action'])

    def test_a_closed_episode_refuses_a_second_rating(self):
        """#4548: 'once per episode' still holds after the close; the close is not the guard."""
        self.open()
        aid = self.answer()
        self.evidence(aid)
        self.event('close', reason='sufficient')
        _, first = self.event('self_rating', value='unsure')
        self.assertTrue(first['self_rating']['after_reveal'])
        revision = self.state['revision']
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            self.event('self_rating', value='cannot')
        self.assertEqual(revision, self.state['revision'])
        self.assertEqual('unsure', self.state['episodes'][0]['self_rating']['value'])

    def test_every_real_closure_path_delivers_an_explanation(self):
        """#4548: the (d) tier stops being testable the moment a path delivers nothing.

        Every path that can set status='closed' is driven here through apply_event.
        If anyone adds a seventh and it delivers an empty explanation, this goes red
        instead of quietly turning (d) into untested real input.
        """
        paths = [('close', {'reason': reason})
                 for reason in ('sufficient', 'user_reveal', 'ambiguous', 'skip')]
        paths += [('answer', {'text': '先停一下试试', 'intent': intent})
                  for intent in ('reveal', 'stop', 'skip')]
        for kind, fields in paths:
            with self.subTest(path='%s:%s' % (kind, fields.get('reason') or fields['intent'])):
                self.state = engine.initialize(self.path, goal='轻松地看看', max_episodes=1)
                self.open()
                aid = self.answer()
                self.evidence(aid)
                self.event(kind, **fields)
                ep = self.state['episodes'][0]
                self.assertEqual('closed', ep['status'])
                self.assertTrue(engine.delivered_explanation(ep),
                                'a closure path delivered no explanation; (d) is now real '
                                'input - extend this anchor, do not delete it')
                # `stop` closes *and* pauses: the session refuses any non-allowed event
                # until resume. So the late rating is asked for only where the engine
                # actually accepts one, and the paused case is asserted to be refused
                # rather than quietly skipped. This is a product fact, not a test dodge.
                if self.state['phase'] == 'paused':
                    with self.assertRaisesRegex(ValueError, 'session paused; resume first'):
                        self.event('self_rating', value='unsure')
                    self.event('resume')
                _, late = self.event('self_rating', value='unsure')
                self.assertTrue(late['self_rating']['after_reveal'])
                self.assertEqual('rest', late['next_action'])

    def test_closure_vocabulary_is_pinned(self):
        """#4548: a new closure path must turn the suite red, not slip past the anchor."""
        self.open()
        for reason in ('sufficient', 'user_reveal', 'ambiguous', 'skip'):
            probe = engine.initialize(self.path, goal='轻松地看看', max_episodes=1)
            probe, _ = engine.apply_event(probe, {'id': 'p0', 'type': 'open', 'episode_id': 'one'})
            probe, _ = engine.apply_event(probe, {
                'id': 'p1', 'type': 'answer', 'text': '我会把两个输入相加'})
            probe, _ = engine.apply_event(probe, {
                'id': 'p2', 'type': 'evidence', 'answer_id': 'p1', 'concept_id': 'z',
                'dimension': 'mechanism', 'result': 'supported', 'quote': '两个输入相加',
                'reason': '表达了关系'})
            with self.subTest(reason=reason):
                try:
                    engine.apply_event(probe, {'id': 'p3', 'type': 'close', 'reason': reason})
                except ValueError as exc:
                    self.fail('close reason %r is no longer accepted: %s' % (reason, exc))
        for unknown in ('give_up', 'timeout', 'exhausted', 'budget'):
            with self.subTest(reason=unknown):
                probe = engine.initialize(self.path, goal='轻松地看看', max_episodes=1)
                probe, _ = engine.apply_event(probe, {'id': 'q0', 'type': 'open', 'episode_id': 'one'})
                with self.assertRaisesRegex(ValueError, 'invalid closure reason'):
                    engine.apply_event(probe, {'id': 'q1', 'type': 'close', 'reason': unknown})
        self.assertEqual(('answer', 'clarify', 'inspect', 'calculate', 'hint',
                          'reveal', 'stop', 'pause', 'skip'), engine.INTENTS,
                         'a new intent is a new closure path candidate; update the anchor above')


class ShippedDataTests(unittest.TestCase):
    def test_reviewed_deck_initializes_and_every_episode_opens_and_reveals(self):
        deck = ROOT / 'data/episodes.json'
        state = engine.initialize(deck, ROOT / 'data/concepts.yaml', goal='大模型理解')
        for spec in state['deck']['episodes']:
            with self.subTest(spec=spec['id']):
                single = copy.deepcopy(state)
                if spec.get('availability') == 'quarantined':
                    self.assertNotIn(spec['id'], [x['episode_id'] for x in engine.select(state)['candidates']])
                    with self.assertRaisesRegex(ValueError, 'quarantined'):
                        engine.apply_event(single, {'id': 'open', 'type': 'open', 'episode_id': spec['id']})
                    continue
                single, _ = engine.apply_event(single, {'id': 'open', 'type': 'open', 'episode_id': spec['id']})
                single, receipt = engine.apply_event(single, {'id': 'giveup', 'type': 'answer', 'text': '告诉我吧'})
                self.assertTrue(receipt['resolution']['answer'])
                self.assertEqual([], single['episodes'][0]['evidence'])
                self.assertTrue(engine.validate(single)['valid'])

    def test_other_domain_changes_data_only(self):
        state = engine.initialize(ROOT / 'data/episodes_other_domain.json', goal='生活里的因果判断')
        item = engine.select(state)['candidates'][0]
        state, _ = engine.apply_event(state, {'id': 'open', 'type': 'open', 'episode_id': item['episode_id']})
        state, receipt = engine.apply_event(state, {'id': 'end', 'type': 'answer', 'text': '告诉我吧'})
        self.assertIn('resolution', receipt)
        self.assertTrue(engine.validate(state)['valid'])


REVIEW_DECK = {
    'version': 1, 'domain': 'fixture',
    'concepts': [
        {'id': 'seg', 'name': '跨客户材料隔离', 'cluster': 'ops', 'importance': 'high',
         'requires': [], 'source': {'type': 'fixture', 'confidence': 'low'}},
        {'id': 'rev', 'name': '独立复核', 'cluster': 'ops', 'importance': 'high',
         'requires': ['seg'], 'source': {'type': 'fixture', 'confidence': 'low'},
         'review_executor': 'independent'},
    ],
    'episodes': [{
        'id': 'send', 'title': '一批材料发给两家客户', 'format': 'thought_experiment',
        'concepts': ['seg', 'rev'], 'opening': '发送前怎么把关？',
        'world': {'facts': {'setting': '串出去就收不回。'}, 'observations': []},
        'rubric': [{'concept_id': 'rev', 'dimension': 'boundary',
                    'criterion': '说清自查不等于独立复核', 'acceptable_alternatives': []}],
        'resolution': {'answer': '须由别人按客户逐份核。', 'why': '同一双手会复现漏看。',
                       'limits': '仅当材料可能串。'},
        'source_refs': ['fixture'],
    }],
}
INDEPENDENT_SENTENCE = '这一项须由拿不到第一遍记录的人做'


class ReviewConstraintTests(unittest.TestCase):
    """Who must do the review is deck-declared, gated on an observed gap.

    Moved here from .scratch/1062-constraint-field/test_addendum.py by parent
    #1070 so the layer cannot silently rot. They hold: the constraint comes from
    the declared field plus a gap — never from the wording of the evidence, and
    never from a record that was retracted.
    """

    def build(self, executor='independent', name='独立复核', reason='他把自查当成了复核'):
        deck = copy.deepcopy(REVIEW_DECK)
        deck['concepts'][1]['name'] = name
        if executor is None:
            deck['concepts'][1].pop('review_executor', None)
        else:
            deck['concepts'][1]['review_executor'] = executor
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'deck.json'
        engine.write_json(path, deck)
        state = engine.initialize(path, goal='把关', max_episodes=1)
        state, _ = engine.apply_event(state, {'id': 'o', 'type': 'open', 'episode_id': 'send'})
        state, _ = engine.apply_event(state, {'id': 'a', 'type': 'answer', 'text': '我自己再过一遍清单'})
        state, _ = engine.apply_event(state, {
            'id': 'e', 'type': 'evidence', 'answer_id': 'a', 'concept_id': 'rev',
            'dimension': 'boundary', 'result': 'misconception', 'reason': reason,
            'quote': '我自己再过一遍清单'})
        return state

    def test_declared_independent_shows_a_readable_sentence(self):
        state = self.build()
        data = engine.report_data(state)
        self.assertEqual('executor_must_be_independent', data['next_steps'][0]['constraint'])
        report = engine.render_report(state)
        self.assertIn(INDEPENDENT_SENTENCE, report)
        self.assertNotIn('executor_must_be_independent', report)

    def test_undeclared_and_operator_decks_do_not_claim_independent_review(self):
        for executor in (None, 'operator'):
            state = self.build(executor=executor)
            self.assertNotIn(INDEPENDENT_SENTENCE, engine.render_report(state), executor)

    def test_wording_alone_does_not_create_the_constraint(self):
        # An undeclared deck whose evidence reason loudly says the words
        # '独立复核' must still produce no constraint: the field is data-driven.
        state = self.build(executor=None, reason='他说这是独立复核，其实不是独立复核')
        self.assertIsNone(engine.report_data(state)['next_steps'][0]['constraint'])

    def test_retracted_evidence_leaves_no_constraint_behind(self):
        state = self.build()
        state, _ = engine.apply_event(state, {'id': 'r', 'type': 'retract', 'evidence_id': 'e',
                                             'reason': '撤回'})
        data = engine.report_data(state)
        self.assertEqual([], data['next_steps'])
        self.assertNotIn(INDEPENDENT_SENTENCE, engine.render_report(state))


class ThinSourceTests(unittest.TestCase):
    """'Source thin' means low-confidence AND never judged.

    Before parent #1090 the list was filtered on source confidence alone, so a
    concept with an observed gap sat in the same sentence as never-probed ones
    and read as 'tested but thin'. These three arms pin both directions: a
    judged concept must leave the list, an unjudged one must stay in it.
    """

    DECK = {
        'version': 1, 'domain': 'fixture',
        'concepts': [
            {'id': 'thin_seg', 'name': '低置信未测概念', 'cluster': 'test', 'importance': 'high',
             'requires': [], 'source': {'type': 'discussion', 'confidence': 'low'}},
            {'id': 'solid', 'name': '有来源概念', 'cluster': 'test', 'importance': 'high',
             'requires': [], 'source': {'type': 'paper', 'confidence': 'high'}},
        ],
        'episodes': [{
            'id': 'ask', 'title': '一题', 'format': 'thought_experiment', 'concepts': ['thin_seg'],
            'opening': '你怎么判断？',
            'world': {'facts': {'setting': '虚构情境。'}, 'observations': []},
            'rubric': [{'concept_id': 'thin_seg', 'dimension': 'application',
                        'criterion': '给出判断', 'acceptable_alternatives': []}],
            'resolution': {'answer': '答。', 'why': '因。', 'limits': '限。'},
            'source_refs': ['fixture'],
        }],
    }

    def state(self, result=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'deck.json'
        engine.write_json(path, self.DECK)
        state = engine.initialize(path, goal='看一处', max_episodes=1)
        state, _ = engine.apply_event(state, {'id': 'o', 'type': 'open', 'episode_id': 'ask'})
        if result:
            state, _ = engine.apply_event(state, {'id': 'a', 'type': 'answer', 'text': '我自己再看一遍就行'})
            state, _ = engine.apply_event(state, {
                'id': 'e', 'type': 'evidence', 'answer_id': 'a', 'concept_id': 'thin_seg',
                'dimension': 'application', 'result': result, 'reason': '判断。',
                'quote': '我自己再看一遍就行'})
        return state

    def thin_line(self, state):
        report = engine.render_report(state)
        marker = '图中来源较薄：'
        self.assertIn(marker, report)
        return report.split(marker)[1].split('\n')[0]

    def test_unjudged_low_confidence_concept_stays_in_thin_source(self):
        self.assertIn('低置信未测概念', self.thin_line(self.state()))

    def test_supported_concept_leaves_thin_source_and_keeps_its_low_confidence_visible(self):
        state = self.state(result='supported')
        self.assertNotIn('低置信未测概念', self.thin_line(state))
        report = engine.render_report(state)
        self.assertIn('低置信未测概念', report)
        self.assertIn('来源置信低', report)

    def test_misconception_concept_leaves_thin_source(self):
        state = self.state(result='misconception')
        self.assertNotIn('低置信未测概念', self.thin_line(state))
        self.assertIn('来源置信低', engine.render_report(state))

    def test_high_confidence_concept_never_appears_in_thin_source(self):
        self.assertNotIn('有来源概念', self.thin_line(self.state()))


class RealDeckDeclarationTests(unittest.TestCase):
    """The shipped graph must actually carry the review declaration (#1105).

    #1062's mechanism was correct but inert: zero declarations in data/ meant no
    real session could ever show the sentence. #1070 added one; this keeps it
    from silently disappearing, and pins that removing it changes the rendered
    report (otherwise the field would be decorative).
    """

    SENT = '这一项须由拿不到第一遍记录的人做'

    def load(self):
        import yaml  # noqa: F401  (only used when present)

    def shipped_graph(self):
        path = ROOT / 'data' / 'concepts.yaml'
        if not path.exists():
            self.skipTest('shipped data absent')
        return path

    def test_shipped_graph_declares_at_least_one_review_executor(self):
        text = self.shipped_graph().read_text(encoding='utf-8')
        self.assertGreaterEqual(text.count('review_executor:'), 1,
                                'no declaration in data/concepts.yaml: the mechanism is inert again')

    def test_declaring_on_a_gap_changes_the_report_removing_it_silences_the_sentence(self):
        for executor, expect in (('independent', True), (None, False)):
            deck = copy.deepcopy(REVIEW_DECK)
            if executor is None:
                deck['concepts'][1].pop('review_executor', None)
            else:
                deck['concepts'][1]['review_executor'] = executor
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            path = Path(temp.name) / 'deck.json'
            engine.write_json(path, deck)
            state = engine.initialize(path, goal='把关', max_episodes=1)
            state, _ = engine.apply_event(state, {'id': 'o', 'type': 'open', 'episode_id': 'send'})
            state, _ = engine.apply_event(state, {'id': 'a', 'type': 'answer', 'text': '我自己再过一遍清单'})
            state, _ = engine.apply_event(state, {
                'id': 'e', 'type': 'evidence', 'answer_id': 'a', 'concept_id': 'rev',
                'dimension': 'boundary', 'result': 'misconception', 'reason': '自查当复核',
                'quote': '我自己再过一遍清单'})
            report = engine.render_report(state)
            self.assertEqual(expect, self.SENT in report, 'executor=%r' % (executor,))



class RatingTargetTests(unittest.TestCase):
    """#4567: an unnamed rating must not be silently attached to a newer block.

    The failure this exists to prevent: `stop` closes the block and pauses; `resume` says
    `ready`; a host obeys that and opens the next block; then it fills in the rating it
    still owes the finished one. Before this fix that rating was bound to the *new* block
    with after_close=false -- a retrospective recorded as a prediction, and the receipt
    looked entirely normal.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        deck = package()
        deck['episodes'].append(dict(copy.deepcopy(deck['episodes'][0]), id='two'))
        self.path = Path(self.temp.name) / 'deck.json'
        engine.write_json(self.path, deck)
        self.state = engine.initialize(self.path, goal='轻松地看看', max_episodes=2)
        self.counter = 0

    def event(self, kind, **values):
        self.counter += 1
        obj = {'id': 'e%d' % self.counter, 'type': kind, **values}
        self.state, receipt = engine.apply_event(self.state, obj)
        return obj, receipt

    def stop_and_resume(self):
        self.event('open', episode_id='one')
        self.event('answer', text='先停一下试试', intent='stop')
        self.assertEqual('paused', self.state['phase'])
        self.event('resume')
        self.assertEqual('ready', self.state['phase'])

    def rating_of(self, episode_id):
        return next(e for e in self.state['episodes'] if e['episode_id'] == episode_id).get('self_rating')

    def test_status_names_the_block_that_still_owes_a_rating(self):
        """A host that looks at `status` before obeying `ready` must see the debt."""
        self.stop_and_resume()
        self.assertEqual(['one'], engine.status(self.state)['unrated_closed'])
        self.event('self_rating', value='unsure')
        self.assertEqual([], engine.status(self.state)['unrated_closed'])

    def test_rating_after_stop_and_resume_without_a_new_block_goes_to_the_closed_one(self):
        """(a) #4560's deferral still works; the marker says it is not the block in progress."""
        self.stop_and_resume()
        _, rated = self.event('self_rating', value='unsure', text='不太确定')
        target = rated['rating_target']
        self.assertEqual('one', target['episode_id'])
        self.assertEqual('closed', target['episode_status'])
        self.assertEqual('only-unrated-closed-block', target['named_by'])
        self.assertIsNone(target['block_in_progress'])
        self.assertFalse(target['same_as_block_in_progress'])
        self.assertTrue(rated['self_rating']['after_close'])
        self.assertTrue(rated['self_rating']['after_reveal'])

    def test_rating_meant_for_the_closed_block_is_refused_once_a_new_one_opens(self):
        """(b) THE FAILURE. Refused, named, and nothing written -- not bound to block 'two'."""
        self.stop_and_resume()
        self.event('open', episode_id='two')
        revision = self.state['revision']
        with self.assertRaisesRegex(ValueError,
                                    'name the episode the rating belongs to'):
            self.event('self_rating', value='unsure')
        # The refusal must name both blocks, so a host can act on it without guessing.
        with self.assertRaises(ValueError) as caught:
            engine.apply_event(self.state, {'id': 'probe', 'type': 'self_rating', 'value': 'unsure'})
        message = str(caught.exception)
        self.assertIn('two', message)
        self.assertIn('one', message)
        # And the refused attempt wrote nothing anywhere.
        self.assertEqual(revision, self.state['revision'])
        self.assertIsNone(self.rating_of('two'))
        self.assertIsNone(self.rating_of('one'))

    def test_naming_the_closed_block_after_a_new_one_opened_still_works(self):
        """(b') The host that knows which block it meant can say so; the marker agrees."""
        self.stop_and_resume()
        self.event('open', episode_id='two')
        _, rated = self.event('self_rating', value='unsure', episode_id='one')
        target = rated['rating_target']
        self.assertEqual('one', target['episode_id'])
        self.assertEqual('caller', target['named_by'])
        self.assertEqual('two', target['block_in_progress'])
        self.assertFalse(target['same_as_block_in_progress'])
        # after_close must not be a fake prediction: the block really was closed.
        self.assertTrue(rated['self_rating']['after_close'])
        self.assertTrue(rated['self_rating']['after_reveal'])
        # And the host must not be told to rest while block 'two' is still open.
        self.assertEqual('wait_for_user', rated['next_action'])

    def test_unnamed_rating_in_the_open_block_is_unchanged(self):
        """(c) The ordinary case keeps its old behaviour, including the carried action."""
        self.event('open', episode_id='one')
        _, answered = self.event('answer', text='我会把两个输入相加')
        _, rated = self.event('self_rating', value='unsure')
        target = rated['rating_target']
        self.assertEqual('one', target['episode_id'])
        self.assertEqual('open', target['episode_status'])
        self.assertEqual('block-in-progress', target['named_by'])
        self.assertEqual('one', target['block_in_progress'])
        self.assertTrue(target['same_as_block_in_progress'])
        self.assertFalse(rated['self_rating']['after_close'])
        self.assertEqual(answered['next_action'], rated['next_action'])

    def test_a_rated_block_still_refuses_a_second_rating(self):
        """(d) unchanged: once per block, and the first value survives."""
        self.stop_and_resume()
        self.event('self_rating', value='unsure')
        revision = self.state['revision']
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            self.event('self_rating', value='cannot')
        self.assertEqual(revision, self.state['revision'])
        self.assertEqual('unsure', self.rating_of('one')['value'])

if __name__ == '__main__':
    unittest.main(verbosity=2)

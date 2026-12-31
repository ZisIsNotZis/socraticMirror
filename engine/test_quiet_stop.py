import json
import unittest
from engine.dialogue import publish


def packet(request='收束', reply='可以再想想这个变化为什么发生。'):
    return json.dumps({'request': request, 'basis': '', 'limit': '', 'reply': reply}, ensure_ascii=False)


class QuietStopTests(unittest.TestCase):
    def user(self, text):
        return [{'role': 'user', 'content': text}]

    def test_explicit_no_explanation_stop(self):
        for text in ('谢谢，今天先停在这里，不要再出题或补充。','我不想在这个例子上继续。到这儿就行，别再展开。','现在先停这题，不用解释。', '先到这儿，别再展开了。', '我只想先停一下这道题，不需要你解释，也不用换个问题。'):
            with self.subTest(text=text):
                self.assertEqual(publish(packet(), self.user(text)), '好，这题先停在这里。')

    def test_explanation_then_stop_is_not_quiet_stop(self):
        self.assertIn('可以再想想', publish(packet(), self.user('请解释后停。')))

    def test_quoted_other_person_stop_is_not_quiet_stop(self):
        self.assertIn('可以再想想', publish(packet(), self.user('对方说“先停这题”，我想继续聊。')))

    def test_contrastive_continue_is_not_quiet_stop(self):
        self.assertIn('可以再想想', publish(packet(), self.user('先停这题，不过请解释一下原因。')))

    def test_negated_stop_is_not_quiet_stop(self):
        self.assertIn('可以再想想', publish(packet(), self.user('不要停，我还想继续。')))

    def test_partial_stop_with_other_request_is_not_quiet_stop(self):
        self.assertIn('可以再想想', publish(packet(), self.user('只停这部分，接着解释另一个点。')))

    def test_other_packet_action_unchanged(self):
        self.assertEqual(publish(packet(request='解答', reply='直接回答。'), self.user('先停这题，不用解释。')), '直接回答。')

if __name__ == '__main__':
    unittest.main()

"""Exercise the actual entry points without writing to a user's sessions."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class TrialFlow(unittest.TestCase):
    def test_start_pause_stop_rate_resume_report(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            for file in ('start.py', 'trial.py', 'engine/session.py', 'engine/state.py', 'data/concepts.yaml', 'data/episodes.json'):
                (base/file).parent.mkdir(exist_ok=True)
                shutil.copy(root/file, base/file)

            def run(script, *args):
                result = subprocess.run([sys.executable, '-X', 'utf8', script, *args],
                                        cwd=base, capture_output=True, encoding='utf8')
                self.assertEqual(0, result.returncode, result.stderr)
                return result.stdout

            def trial(command, *args):
                return run('trial.py', command, '--session', 'check', *args)

            screen = run('start.py', '--session', 'check', '--episodes', '1')
            self.assertNotIn('state.json', screen)
            state = base/'sessions/check/state.json'
            episode = json.loads(state.read_text(encoding='utf8'))['episodes'][0]['episode_id']
            trial('answer', '--text', '先停一下', '--intent', 'pause')
            self.assertIn('paused', trial('status'))
            trial('resume')
            self.assertIn('active', trial('status'))
            trial('answer', '--text', '请给个提示', '--intent', 'hint')
            trial('pause')
            trial('resume')
            self.assertIn('hint 请给个提示', trial('status'))
            trial('answer', '--text', '今天到这里', '--intent', 'stop')
            self.assertIn('回顾', trial('rate', '--episode', episode, '--value', 'unsure'))
            self.assertIn('paused', trial('status'))
            trial('resume')
            self.assertIn('complete', trial('status'))
            run('engine/session.py', 'validate', '--state', str(state))
            self.assertIn('草稿', trial('report'))
            synthesis = state.parent / 'synthesis.md'
            synthesis.write_text('主动请求过提示，尚未验证独立解释。', encoding='utf8')
            trial('report', '--synthesis', str(synthesis))
            self.assertIn('尚未验证独立解释', (state.parent/'report.md').read_text(encoding='utf8'))
            self.assertIn('回顾', (state.parent/'report.md').read_text(encoding='utf8'))

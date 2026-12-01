#!/usr/bin/env python3
"""diagnose_prompt.py 回归测试（兼容 pytest、unittest discover 与直接执行）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
from diagnose_prompt import diagnose  # noqa: E402

MUSIC = '同时要求「无配乐」与「加配乐」'
SUBS = '同时禁止与要求字幕'
STATIC = '声明静止机位又要求运镜'


class DiagnosePromptTest(unittest.TestCase):
    def test_chinese_negation_and_controls(self):
        cases = [
            ('Diegetic sound only, no music. 无提示笑点的音效或配乐。', set(), '长否定句不误报'),
            ('No subtitles. 画面里没有字幕。', set(), '「没有」算否定'),
            ('Diegetic sound only, no music. 无罐头笑声、配乐。', set(), '顿号列举仍在否定内'),
            ('Diegetic sound only, no music. 结尾加配乐。', {MUSIC}, '正控：真矛盾必须报'),
            ('No subtitles. 不要停顿，加字幕。', {SUBS}, '正控：否定不跨逗号'),
            ('No subtitles. 只有环境声。', set(), '空对照'),
        ]
        for text, want, why in cases:
            with self.subTest(why=why):
                got = set(diagnose(text)['contradictions']) & {MUSIC, SUBS}
                self.assertEqual(got, want)

    def test_never_locked_off_with_push_in_is_not_contradiction(self):
        text = 'Slow push-in with handheld drift. never locked off on a tripod.'
        self.assertNotIn(STATIC, diagnose(text)['contradictions'])

    def test_true_static_with_push_in_is_contradiction(self):
        text = 'Locked off static camera. Slow push-in toward the face.'
        self.assertIn(STATIC, diagnose(text)['contradictions'])

    def test_synonym_constraints_recognized(self):
        text = (
            'ACTION TIMING\nno empty first frame. no lens distortion. '
            'grounded physics. avoid eye contact with camera. natural motion blur.'
        )
        missing = {m['id'] for m in diagnose(text)['missing_constraints']}
        for cid in ('no_empty_first_frame', 'no_fisheye', 'no_floating', 'no_look_at_lens', 'shutter_cadence'):
            self.assertNotIn(cid, missing)

    def test_char_budget_flag(self):
        r = diagnose('A' * 5001, max_chars=5000)
        self.assertTrue(r['spec']['over_char_budget'])
        self.assertTrue(any('5000' in w for w in r['warnings']))


if __name__ == '__main__':
    unittest.main()

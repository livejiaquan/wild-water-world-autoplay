"""In-memory alliance and simulated input only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'waterbot'))
import rank_bot as bot


class RankFlow(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(42)
        self.roster = [
            dict(name=str(i), rank=3 if i < 20 else 2,
                 score=f'{i+1}.00K', rows=[rng.integers(0, 255, (126, 554, 3), np.uint8)])
            for i in range(22)]
        self.calls = []

    def execute(self, refuse=False, preview=False, drift=False):
        def change(game, member, target):
            self.calls.append((member['name'], target))
            if refuse and member['name'] == '21':
                return
            self.roster = [m for m in self.roster if m['name'] != member['name']]
            self.roster.insert(0, dict(member, rank=target))
            if drift:      # member '1' (lowest R3 but one) earns a lot meanwhile
                self.roster = [dict(m, score='1.99M') if m['name'] == '1' else m
                               for m in self.roster]

        with patch.object(bot, 'read_roster', side_effect=lambda game: self.roster), \
                patch.object(bot, 'change', side_effect=change):
            bot.run(None, not preview)

    def test_reordered(self):
        self.execute()
        self.assertEqual(self.calls, [('0', 2), ('21', 3), ('1', 2), ('20', 3)])

    def test_rollback(self):
        with self.assertRaisesRegex(RuntimeError, '升職未生效'):
            self.execute(refuse=True)
        self.assertEqual(self.calls, [('0', 2), ('21', 3), ('0', 3)])

    def test_changed_score(self):
        # Merit that changes mid-run is re-planned, not a stop: '1' is now safe, '2' goes.
        self.execute(drift=True)
        self.assertEqual(self.calls, [('0', 2), ('21', 3), ('2', 2), ('20', 3)])

    def test_preview(self):
        self.execute(preview=True)
        self.assertEqual(self.calls, [])

    def test_vacancy(self):
        self.roster = self.roster[1:]
        self.execute()
        self.assertEqual(self.calls[0], ('21', 3))

    def test_accept_real_prompt(self):
        a = np.zeros((1440, 1004, 3), np.uint8)
        cases = [
            (2, '確定將茉茉⑤的職位變更為正式嗎？'),
            (3, '確定將player01的職位變更為精英嗎?'),
            (2, '任命為R2後，是否確認任命？'),
        ]
        for target, body in cases:
            with patch.object(bot, 'text', side_effect=['職位變更', body, '今日不再提示', '確定']):
                bot.validate_prompt(a, target)

    def test_reject_wrong_prompt(self):
        a = np.zeros((1440, 1004, 3), np.uint8)
        cases = [
            (2, '任命為R1'),
            (2, '任命為R3'),
            (2, '是否確認'),
            (2, '將R2任命為R1'),
            (2, '確定將茉茉⑤的職位變更為後備嗎？'),
            (2, '確定將茉茉⑤的職位變更為精英嗎？'),
            (2, '確定將的職位變更為正式的職位變更為後備嗎？'),
            (3, '確定將茉茉⑤的職位變更為正式嗎？'),
            (1, '確定將茉茉⑤的職位變更為後備嗎？'),
        ]
        for target, body in cases:
            with patch.object(bot, 'text', side_effect=['職位變更', body]):
                with self.assertRaises(RuntimeError):
                    bot.validate_prompt(a, target)

    def test_stale_checkbox(self):
        game = bot.Game.__new__(bot.Game)
        game.kind = 'edit'
        game.inverse = np.eye(2, 3)
        game.a = np.zeros((1440, 1004, 3), np.uint8)
        fresh = game.a.copy()
        fresh[742:766, 470:494] = 255
        with patch.object(game, 'frame', return_value=fresh):
            with self.assertRaisesRegex(RuntimeError, '任命選項'):
                game.send((502, 926))

    def test_overlapping_header_is_retried(self):
        from unittest.mock import MagicMock
        game = MagicMock()
        game.frame.return_value = np.zeros((1440, 1004, 3), np.uint8)
        with patch.object(bot, 'text', return_value='成員列表'), \
                patch.object(bot, 'sections', return_value=[(548, 3)]), \
                patch.object(bot.time, 'sleep'), \
                patch.object(bot, 'stable_header', side_effect=[False, False, True]):
            bot.page(game)
        self.assertEqual(game.send.call_count, 1)        # waited once, then nudged once
        with patch.object(bot, 'text', return_value='成員列表'), \
                patch.object(bot, 'sections', return_value=[(548, 3)]), \
                patch.object(bot.time, 'sleep'), \
                patch.object(bot, 'stable_header', return_value=False):
            with self.assertRaisesRegex(RuntimeError, '一直重疊'):
                bot.page(game)

    def test_dialog_name_found_at_larger_size(self):
        rng = np.random.default_rng(3)
        row, other = (np.full((126, 554, 3), 225, np.uint8) for _ in range(2))
        for r in (row, other):
            r[12:34, 140:260] = rng.integers(0, 255, (22, 120, 1))     # a "name"
        dialog = np.full((1440, 1004, 3), 225, np.uint8)
        big = cv2.resize(row[2:46, 132:420], None, fx=1.3, fy=1.3)
        dialog[530:530 + big.shape[0], 310:310 + big.shape[1]] = big
        self.assertGreater(bot.name_match(dialog, row), .85)
        self.assertLess(bot.name_match(dialog, other), .85)

    def test_stop_before_confirm_changes_nothing(self):
        def refuse(game, member, target):
            raise RuntimeError('任命視窗與目標玩家不符')
        with patch.object(bot, 'read_roster', side_effect=lambda game: self.roster), \
                patch.object(bot, 'open_and_tick', side_effect=refuse), \
                patch('builtins.print') as shown:
            with self.assertRaisesRegex(bot.Untouched, '沒有改動任何人的職位'):
                bot.run(None, True)
        self.assertFalse(any('只剩' in str(c) for c in shown.call_args_list))

    def test_stop_on_confirm_prompt_changes_nothing(self):
        from unittest.mock import MagicMock
        game = MagicMock()
        game.frame.return_value = np.zeros((1440, 1004, 3), np.uint8)
        with patch.object(bot, 'read_roster', side_effect=lambda g: self.roster), \
                patch.object(bot, 'open_and_tick'), \
                patch.object(bot.time, 'sleep'), \
                patch.object(bot, 'text', side_effect=['職位變更', '職位變更', '確定將茉茉的職位變更為後備嗎？']), \
                patch('builtins.print') as shown:
            with self.assertRaisesRegex(bot.Untouched, '沒有改動任何人的職位'):
                bot.run(game, True)
        self.assertFalse(any('只剩' in str(c) for c in shown.call_args_list))

    def test_header_transition(self):
        a = np.zeros((1440, 1004, 3), np.uint8)
        self.assertTrue(bot.stable_header(a))
        a[606, 141] = 200
        self.assertFalse(bot.stable_header(a))

    def test_unreadable_names(self):
        groups = [dict(name='', rank=3, score='1.00K'), dict(name='A', rank=2, score='2.00K'),
                  dict(name='A', rank=2, score='3.00K'), dict(name=' ', rank=2, score='0')]
        bot.label(groups)
        names = [g['name'] for g in groups]
        self.assertEqual(len(set(names)), 4)
        self.assertTrue(all(names))
        self.assertEqual(bot.plan(groups, 4, 2), ([groups[0]], [groups[2], groups[1]]))

    def test_read_roster_without_names(self):
        frame = np.zeros((1440, 1004, 3), np.uint8)
        rows = [(3, 610, self.roster[0]['rows'][0]), (2, 875, self.roster[1]['rows'][0])]
        with patch.object(bot, 'pages', return_value=[frame]), \
                patch.object(bot, 'sections', return_value=[(548, 3), (800, 2)]), \
                patch.object(bot, 'located_rows', return_value=rows), \
                patch('ocr.ocr', return_value=[('0/1', 0, 0, 1)]), \
                patch('rank_video.read_names', side_effect=AssertionError), \
                patch('rank_video.read_column', return_value=['1.41M', '1.42M']), \
                patch('rank_digits.read', side_effect=[('1.41M', .01), ('1.42M', .01)]):
            result = bot.read_roster(None)
        self.assertEqual([r['name'] for r in result], ['成員 01', '成員 02'])
        self.assertEqual([r['score'] for r in result], ['1.41M', '1.42M'])

    def test_shifted_row_is_same_member(self):
        # The same row cropped a few pixels lower must not count as a new member.
        canvas = np.random.default_rng(7).integers(0, 255, (140, 554, 3), np.uint8)
        a, b = canvas[:126], canvas[4:130]
        self.assertTrue(bot.same(b, a))

    def test_merit_reading(self):
        from rank_plan import merit
        from rank_video import clean
        self.assertEqual(merit('812'), 812)           # under 1K is a plain number
        self.assertEqual(merit('1M'), merit('1.00M'))  # the game drops a .00 fraction
        self.assertEqual(merit(clean('1,35M')), merit('1.35M'))
        self.assertEqual(clean('1O.0OK'), '10.00K')

    def test_glyph_reader(self):
        import rank_digits
        for value in ('4.30M', '568.38K', '0', '35', '1M'):
            ink = np.hstack([np.pad(rank_digits.TEMPLATES[c], ((0, 0), (1, 1))) for c in value])
            gray = (232 - 200 * ink).clip(0, 255).astype(np.uint8)
            crop = np.full((50, 130), 232, np.uint8)
            crop[12:12 + gray.shape[0], 10:10 + gray.shape[1]] = gray
            crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
            h = rank_digits.text_height([crop])
            self.assertEqual(rank_digits.read(crop, h)[0], value)
        self.assertIsNone(rank_digits.read(np.full((50, 130, 3), 232, np.uint8), 22)[0])

    def test_value_needs_glyph_and_ocr_agreement(self):
        import rank_video
        from collections import Counter
        crop_rows = [np.zeros((126, 554, 3), np.uint8)]
        cases = [('332.85K', ['832.85K', '832.85K'], '?'),       # OCR's 3->8 slip is refused
                 ('332.85K', ['832.85K', '332.85K'], '332.85K'),
                 (None, ['1.42M', '1.42M'], '?'),                # no glyph read, no value
                 ('0', ['', ''], '0')]                           # Vision drops a lone 0
        for glyphs, ocr, expected in cases:
            groups = [dict(rows=crop_rows, ranks=Counter({3: 1}))]
            reads = iter(ocr)
            with patch.object(rank_video, 'read_column', side_effect=lambda imgs, langs, scale: [next(reads)]), \
                    patch('rank_digits.read', return_value=(glyphs, .01)), \
                    patch('rank_digits.text_height', return_value=22.0), \
                    patch.object(rank_video, 'is_zero', return_value=False):
                rank_video.recognize(groups, names=False)
            self.assertEqual(groups[0]['score'], expected, (glyphs, ocr))

    def test_reject_wrong_name(self):
        a, b = [m['rows'][0] for m in self.roster[:2]]
        b[:, :130] = a[:, :130]
        self.assertFalse(bot.same(a, b))


if __name__ == '__main__':
    unittest.main()

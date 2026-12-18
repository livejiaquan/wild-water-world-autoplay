"""In-memory alliance and simulated input only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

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
            if drift:
                self.roster[-1] = dict(self.roster[-1], score='1.99M')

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
        with self.assertRaisesRegex(RuntimeError, '功勳改變'):
            self.execute(drift=True)
        self.assertEqual(len(self.calls), 1)

    def test_preview(self):
        self.execute(preview=True)
        self.assertEqual(self.calls, [])

    def test_vacancy(self):
        self.roster = self.roster[1:]
        self.execute()
        self.assertEqual(self.calls[0], ('21', 3))

    def test_reject_wrong_prompt(self):
        a = np.zeros((1440, 1004, 3), np.uint8)
        for body in ['任命為R1', '任命為R3', '是否確認', '將R2任命為R1']:
            with patch.object(bot, 'text', side_effect=['職位變更', body]):
                with self.assertRaises(RuntimeError):
                    bot.validate_prompt(a, 2)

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

    def test_header_transition(self):
        a = np.zeros((1440, 1004, 3), np.uint8)
        self.assertTrue(bot.stable_header(a))
        a[606, 141] = 200
        self.assertFalse(bot.stable_header(a))

    def test_reject_wrong_name(self):
        a, b = [m['rows'][0] for m in self.roster[:2]]
        b[:, :130] = a[:, :130]
        self.assertFalse(bot.same(a, b))


if __name__ == '__main__':
    unittest.main()

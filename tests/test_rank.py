"""Offline tests. Never ship real member names or screenshots."""
import sys
import unittest
from unittest.mock import patch
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'waterbot'))
from rank_plan import merit, plan
from rank_video import is_zero, visible_rows, recognize, sections


def member(name, rank, score):
    return dict(name=name, rank=rank, score=score)


class RankTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(merit('0'), 0)
        self.assertEqual(merit('1.42M'), 1420000)
        self.assertEqual(merit('942.12K'), 942120)
        self.assertEqual(merit('1M'), 1000000)     # the game drops a .00 fraction
        # '146M' (1.46M with the dot lost) is now a valid shape; recognize() needs the
        # glyph reader to agree, which reads the dot.
        for bad in ['1.4M', '0.1K', '?', '', '1.41', '1.42MM']:
            with self.assertRaises(ValueError):
                merit(bad)

    def test_cutoff(self):
        a = member('A', 3, '1.41M')
        b = member('B', 3, '1.42M')
        c = member('C', 2, '1.42M')
        self.assertEqual(plan([a, b, c], 3, 2), ([a], [c]))
        self.assertEqual(plan([c, b], 2, 1), ([], []))

    def test_vacancy(self):
        a = member('A', 2, '0')
        self.assertEqual(plan([a], 1), ([], [a]))

    def test_incomplete(self):
        a = member('A', 2, '1.42M')
        for rows in [[a], [a, a], [a, member('B', 4, '1.11M')],
                     [a, member('B', 3, '?')]]:
            with self.assertRaises(ValueError):
                plan(rows, 2)

    def test_missing_and_duplicate_names_do_not_change_ranking(self):
        rows = [member('', 3, '1.00M'), member('A', 2, '1.42M'), member('A', 2, '1.41M')]
        self.assertEqual(plan(rows, 3, 1), ([rows[0]], [rows[1]]))
        for row in rows:
            del row['name']
        self.assertEqual(plan(rows, 3, 1), ([rows[0]], [rows[1]]))

    def test_live_scan_never_requests_name_ocr(self):
        row = np.full((126, 554, 3), 220, np.uint8)
        group = dict(rows=[row], ranks=Counter({2: 1}))
        with patch('rank_video.read_names', side_effect=AssertionError), \
                patch('rank_video.read_column', return_value=['1.42M']), \
                patch('rank_digits.read', return_value=('1.42M', .01)):
            recognize([group], names=False)
        self.assertEqual((group['name'], group['score']), ('', '1.42M'))

    def test_resized_badge_gap(self):
        image = np.zeros((1440, 1004, 3), np.uint8)
        image[548:599, 140:805] = 220
        image[562:567, 141] = 100
        image[581:588, 161:173] = (146, 28, 129)
        self.assertEqual(list(sections(image)), [(548, 3)])

    def test_zero_with_icon_noise(self):
        import cv2
        image = np.full((50, 130, 3), 225, np.uint8)
        for axes in [(7, 10), (3, 6)]:
            cv2.ellipse(image, (10, 24), axes, 0, 0, 360, (0, 0, 0), 1)
        image[27:29, 0] = 0
        self.assertTrue(is_zero(image))
        image[20:30, 30] = 0
        self.assertFalse(is_zero(image))

    def test_blank(self):
        self.assertFalse(is_zero(np.full((50, 130, 3), 225, np.uint8)))
        self.assertFalse(list(visible_rows(np.zeros((1440, 1004, 3), np.uint8))))


if __name__ == '__main__':
    unittest.main()

import unittest

from cronlint.cli import find_overlaps, parse_line


class WindowRegressionTest(unittest.TestCase):
    def test_zero_window_only_matches_exact_minutes(self):
        left = parse_line('0 * * * * left', 1)
        right = parse_line('1 * * * * right', 2)
        exact = parse_line('0 * * * * exact', 3)
        self.assertEqual(find_overlaps([left, right], 0), [])
        self.assertEqual(len(find_overlaps([left, exact], 0)), 1)

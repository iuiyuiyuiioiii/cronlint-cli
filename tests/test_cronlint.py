import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from cronlint.cli import (
    CronFieldError,
    closest_gap,
    find_overlaps,
    main,
    parse_field,
    parse_line,
)


class ParseFieldTest(unittest.TestCase):
    def test_lists_ranges_and_steps(self):
        self.assertEqual(parse_field('*/15', 0, 59, 'minute'), {0, 15, 30, 45})
        self.assertEqual(parse_field('1-5/2', 0, 59, 'minute'), {1, 3, 5})
        self.assertEqual(parse_field('1,2,3', 0, 59, 'minute'), {1, 2, 3})

    def test_day_of_week_seven_maps_to_sunday(self):
        self.assertEqual(parse_field('7', 0, 7, 'day-of-week'), {0})

    def test_out_of_range_value_is_rejected(self):
        with self.assertRaises(CronFieldError):
            parse_field('60', 0, 59, 'minute')


class ParseLineTest(unittest.TestCase):
    def test_comments_and_environment_lines_are_ignored(self):
        self.assertIsNone(parse_line('# backup', 1))
        self.assertIsNone(parse_line('SHELL=/bin/sh', 2))

    def test_job_fields_are_expanded(self):
        job = parse_line('*/5 9-17 * * 1-5 run-check', 4)
        self.assertIsNotNone(job)
        self.assertEqual(job.line_no, 4)
        self.assertEqual(job.minute, {0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55})
        self.assertEqual(job.hour, set(range(9, 18)))
        self.assertEqual(job.dow, {1, 2, 3, 4, 5})
        self.assertEqual(job.command, 'run-check')

    def test_special_schedule_is_rejected(self):
        with self.assertRaises(CronFieldError):
            parse_line('@daily run-check', 1)


class OverlapTest(unittest.TestCase):
    def test_closest_gap_wraps_midnight(self):
        early = parse_line('0 0 * * * early', 1)
        late = parse_line('30 23 * * * late', 2)
        gap, left, right = closest_gap(early, late)
        self.assertEqual(gap, 30)
        self.assertEqual((left, right), (0, 1410))

    def test_window_boundary_is_inclusive(self):
        hourly = parse_line('0 * * * * hourly', 1)
        half = parse_line('30 * * * * half', 2)
        self.assertEqual(len(find_overlaps([hourly, half], 30)), 1)
        self.assertEqual(find_overlaps([hourly, half], 29), [])


class MainTest(unittest.TestCase):
    def test_json_output_and_exit_code_for_invalid_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'crontab.txt'
            path.write_text('61 * * * * bad\n', encoding='utf-8')
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([str(path), '--json'])
            payload = json.loads(buffer.getvalue())
            self.assertEqual(code, 1)
            self.assertEqual(payload['jobs'], 0)
            self.assertEqual(payload['issues'][0]['line'], 1)

    def test_clean_file_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'crontab.txt'
            path.write_text('0 * * * * ok\n', encoding='utf-8')
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([str(path)])
            self.assertEqual(code, 0)
            self.assertIn('no issues', buffer.getvalue())

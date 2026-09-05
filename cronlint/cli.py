'''Parse crontab files and report invalid fields or close schedules.'''

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MONTH_NAMES = {
    'JAN': 1,
    'FEB': 2,
    'MAR': 3,
    'APR': 4,
    'MAY': 5,
    'JUN': 6,
    'JUL': 7,
    'AUG': 8,
    'SEP': 9,
    'OCT': 10,
    'NOV': 11,
    'DEC': 12,
}
DOW_NAMES = {
    'SUN': 0,
    'MON': 1,
    'TUE': 2,
    'WED': 3,
    'THU': 4,
    'FRI': 5,
    'SAT': 6,
}
ENV_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*\s*=')


class CronFieldError(ValueError):
    '''Raised when a cron field cannot be parsed.'''


@dataclass(frozen=True)
class Job:
    line_no: int
    minute: set[int]
    hour: set[int]
    dom: set[int]
    month: set[int]
    dow: set[int]
    command: str


@dataclass(frozen=True)
class Issue:
    line_no: int
    message: str


@dataclass(frozen=True)
class Overlap:
    left: Job
    right: Job
    gap_minutes: int
    left_time: str
    right_time: str


def _resolve_value(token: str, names: dict[str, int] | None) -> int:
    upper = token.upper()
    if names is not None and upper in names:
        return names[upper]
    if not token.isdigit():
        raise CronFieldError(f'invalid value {token!r}')
    return int(token)


def parse_field(
    text: str,
    low: int,
    high: int,
    label: str,
    names: dict[str, int] | None = None,
) -> set[int]:
    values: set[int] = set()
    for part in text.split(','):
        if not part:
            raise CronFieldError('empty list item')
        step = 1
        base = part
        if '/' in part:
            base, step_text = part.split('/', 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise CronFieldError('step must be a positive integer')
            step = int(step_text)
        if base == '*':
            start, end = low, high
        elif '-' in base:
            left, right = base.split('-', 1)
            start = _resolve_value(left, names)
            end = _resolve_value(right, names)
            if end < start:
                raise CronFieldError('range end is before range start')
        else:
            start = _resolve_value(base, names)
            end = high if step > 1 else start
        if start < low or end > high:
            raise CronFieldError(f'value outside {low}-{high}')
        values.update(range(start, end + 1, step))
    if label == 'day-of-week' and 7 in values:
        values.discard(7)
        values.add(0)
    if not values:
        raise CronFieldError('field has no values')
    return values


def _field(
    text: str,
    low: int,
    high: int,
    label: str,
    names: dict[str, int] | None = None,
) -> set[int]:
    try:
        return parse_field(text, low, high, label, names)
    except CronFieldError as exc:
        raise CronFieldError(f'{label} field {text!r}: {exc}') from exc


def parse_line(line: str, line_no: int) -> Job | None:
    stripped = line.strip()
    if not stripped or stripped.startswith('#'):
        return None
    if ENV_RE.match(stripped):
        return None
    if stripped.startswith('@'):
        raise CronFieldError('special @ schedules are not supported')
    parts = stripped.split(None, 5)
    if len(parts) < 6:
        raise CronFieldError('expected five time fields and a command')
    minute, hour, dom, month, dow, command = parts
    return Job(
        line_no=line_no,
        minute=_field(minute, 0, 59, 'minute'),
        hour=_field(hour, 0, 23, 'hour'),
        dom=_field(dom, 1, 31, 'day-of-month'),
        month=_field(month, 1, 12, 'month', MONTH_NAMES),
        dow=_field(dow, 0, 7, 'day-of-week', DOW_NAMES),
        command=command,
    )


def load_jobs(path: Path) -> tuple[list[Job], list[Issue]]:
    jobs: list[Job] = []
    issues: list[Issue] = []
    for line_no, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        try:
            job = parse_line(line, line_no)
        except CronFieldError as exc:
            issues.append(Issue(line_no, str(exc)))
            continue
        if job is not None:
            jobs.append(job)
    return jobs, issues


def firing_minutes(job: Job) -> list[int]:
    return sorted(hour * 60 + minute for hour in job.hour for minute in job.minute)


def closest_gap(left: Job, right: Job) -> tuple[int, int, int]:
    left_minutes = firing_minutes(left)
    right_minutes = firing_minutes(right)
    best = 1440
    best_pair = (left_minutes[0], right_minutes[0])
    for first in left_minutes:
        for second in right_minutes:
            gap = abs(first - second)
            gap = min(gap, 1440 - gap)
            if gap < best:
                best = gap
                best_pair = (first, second)
                if best == 0:
                    return 0, first, second
    return best, best_pair[0], best_pair[1]


def format_minute(value: int) -> str:
    return f'{value // 60:02d}:{value % 60:02d}'


def find_overlaps(jobs: list[Job], window: int) -> list[Overlap]:
    overlaps: list[Overlap] = []
    for index, left in enumerate(jobs):
        for right in jobs[index + 1:]:
            gap, first, second = closest_gap(left, right)
            if gap <= window:
                overlaps.append(
                    Overlap(left, right, gap, format_minute(first), format_minute(second))
                )
    return overlaps


def _render_text(
    path: Path,
    jobs: list[Job],
    issues: list[Issue],
    overlaps: list[Overlap],
    window: int,
) -> str:
    lines: list[str] = []
    if not issues and not overlaps:
        lines.append(f'{path}: {len(jobs)} jobs, no issues')
    for issue in issues:
        lines.append(f'{path}:{issue.line_no}: invalid {issue.message}')
    for overlap in overlaps:
        lines.append(
            f'{path}:{overlap.left.line_no} and {overlap.right.line_no} overlap '
            f'within {window}m: {overlap.left_time} vs {overlap.right_time} '
            f'({overlap.gap_minutes}m)'
        )
    return '\n'.join(lines)


def _payload(
    path: Path,
    jobs: list[Job],
    issues: list[Issue],
    overlaps: list[Overlap],
) -> dict[str, object]:
    return {
        'file': str(path),
        'jobs': len(jobs),
        'issues': [
            {'line': issue.line_no, 'message': issue.message}
            for issue in issues
        ],
        'overlaps': [
            {
                'lines': [overlap.left.line_no, overlap.right.line_no],
                'gap_minutes': overlap.gap_minutes,
                'first': overlap.left_time,
                'second': overlap.right_time,
            }
            for overlap in overlaps
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='cronlint',
        description='Validate crontab fields and report close schedules.',
    )
    parser.add_argument('crontab', type=Path, help='crontab file to inspect')
    parser.add_argument(
        '--window',
        type=int,
        default=60,
        help='overlap window in minutes (default: 60)',
    )
    parser.add_argument('--json', action='store_true', help='emit JSON instead of text')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.window < 0:
        parser.error('--window must be zero or greater')
    try:
        jobs, issues = load_jobs(args.crontab)
    except OSError as exc:
        print(f'cronlint: {exc}', file=sys.stderr)
        return 2
    overlaps = find_overlaps(jobs, args.window)
    if args.json:
        print(json.dumps(_payload(args.crontab, jobs, issues, overlaps), indent=2))
    else:
        print(_render_text(args.crontab, jobs, issues, overlaps, args.window))
    return 1 if issues or overlaps else 0


if __name__ == '__main__':
    raise SystemExit(main())

# cronlint-cli

Parse a crontab file, validate every time field, and report jobs whose next
starts fall within a configurable window. Day-of-month and weekday fields are
validated but overlap checks use minute-of-day only.

```sh
python -m cronlint crontab.txt --window 60
```

Use `--json` for machine-readable output. Exit status is 0 when clean, 1 when
invalid fields or overlapping schedules are found, and 2 for usage or read
errors.

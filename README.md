# CronGhost

CronGhost runs a local command, measures its output, and publishes the artifact after validation. A job that exits successfully can still produce a `SILENT_FAILURE`. The CLI records each attempt in SQLite and prints one JSON object per attempt.

## Try the backup demo

From this directory, run the following with Python 3.11 or later. All dependencies are in the Python standard library.

~~~powershell
python -m cronghost demo empty-output
python -m cronghost status --job demo-backup
~~~

On a fresh database the demo creates five healthy backups, then injects an empty backup and retries. Look for `exit_code: 0`, `status: "SILENT_FAILURE"`, and a quarantine path on the same attempt. The next attempt links back to it through `retry_of`. Other demo scenarios are `partial-sync`, `zombie-slowdown`, and `garbage-template`.

For a compact view in PowerShell:

~~~powershell
python -m cronghost demo partial-sync | ForEach-Object { $_ | ConvertFrom-Json } | Format-Table status,exit_code,row_count,reasons -Wrap
~~~

## Wrap a job

~~~powershell
python -m cronghost run --job example --artifact report.csv --format csv -- python -c "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'id,value\n1,ready\n')" "{artifact}"
python -m cronghost status --job example
~~~

Supply a staged filename with `--artifact`. Configure your command to write to the supplied `{artifact}` path or read `CRONGHOST_ARTIFACT` from its environment. A command that writes to a hardcoded production path can still modify that file. Consumers can read `jobs[].published_artifact` from `status` and resolve it relative to the state directory (default `.cronghost`). Use `--state DIRECTORY` before the subcommand to select a different directory.

Each accepted version has its own file. A SQLite transaction publishes the current version and records the attempt together. A failed attempt leaves the publication pointer intact. A process interruption between moving a file and committing the transaction can leave an unreferenced file in the state directory.

## Detection and retries

- Missing and empty artifacts fail on the first run. Format options include binary, text lines, CSV with a header, and JSON arrays. CSV checks row width, and JSON validates syntax and counts array elements.
- After three accepted runs, byte size and row count must stay within 40% to 250% of the rolling median. Duration must stay within 20% to 300%. The baseline uses up to 20 accepted attempts. Each scored attempt stores its reference medians and median absolute deviations. Fixed ratios determine the verdict.
- Each file gets a SHA-256 digest and a Shannon entropy measurement. Use `--expect-unique` for jobs where matching any of the previous 20 accepted hashes indicates a stale result.
- Retries default to zero. Set `--retries 1` for a job that can safely run again. Each retry gets a fresh staged path. The wrapper returns 0 on eventual success, 1 on exhausted job failures, and 2 on a CLI or internal error.

## Live dashboard

Run `python -m cronghost server` and open [Run monitor](http://127.0.0.1:8765/). Select a job to see its latest 100 attempts, the observed values against their baseline, and the reasons for each failed check. Select a run ID to inspect it or follow its retry link. The Quarantine tab lists attempts with stored rejected artifacts. Run another CLI demo in a second terminal and the monitor refreshes within a few seconds.

The server includes the built React dashboard. To rebuild it after editing the UI, run `npm ci` and `npm run build` from the `web` directory.

## Local REST API

Run `python -m cronghost server` from the same directory as your CLI jobs. Open `http://127.0.0.1:8765/api` to see the routes. Use `--port` after `server` to select a different port. Press Ctrl+C in the server terminal to stop it.

| GET endpoint | Records returned |
| --- | --- |
| `/api/jobs` | Jobs and their current published artifact |
| `/api/runs` | All attempts, newest first |
| `/api/anomalies` | Failed commands and silent failures, including their reasons |
| `/api/quarantine` | Failed attempts for which an artifact was stored |

All endpoints accept a `job` filter. The three attempt lists accept `limit` (default 20, maximum 200) and `offset` (default 0). For example, `/api/runs?job=demo-backup&limit=2` shows the two latest backup attempts. The server reads committed history on each request.

## Verify

~~~powershell
python -m unittest discover -s tests -v
~~~

The integration tests exercise the public CLI, all four demo faults, missing output, nonzero exits, quarantine, and linked retries. The backup recovery test hashes the previously published file after the failure and checks which file is current after recovery.


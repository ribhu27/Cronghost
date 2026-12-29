import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .core import run_job, status_report


SCENARIOS = {
    "empty-output": ("backup", "backup.sql", "lines"),
    "partial-sync": ("etl", "items.csv", "csv"),
    "zombie-slowdown": ("backup", "backup.sql", "lines"),
    "garbage-template": ("scraper", "prices.json", "json"),
}


def emit(result):
    print(json.dumps(result, ensure_ascii=True), flush=True)


def demo(root, scenario):
    job, filename, kind = SCENARIOS[scenario]
    job = f"demo-{job}"
    fixture = [sys.executable, str(Path(__file__).with_name("demo_job.py")), kind]
    previous = status_report(root, job)["runs"]
    healthy = sum(row["status"] == "GOOD" for row in previous)
    for _ in range(max(0, 5 - healthy)):
        result, = run_job(root, job, filename, kind, fixture + ["none"])
        emit(result)
        if result["status"] != "GOOD":
            return 1
    attempts = list(run_job(root, job, filename, kind, fixture + [scenario], retries=1))
    for result in attempts:
        emit(result)
    return int([r["status"] for r in attempts] != ["SILENT_FAILURE", "GOOD"])


def main():
    parser = argparse.ArgumentParser(prog="cronghost")
    parser.add_argument("--state", type=Path, default=Path(".cronghost"),
                        help="database and artifact directory")
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run", help="execute a job with a staged output file")
    run.add_argument("--job", required=True)
    run.add_argument("--artifact", required=True, help="staged filename, e.g. backup.sql")
    run.add_argument("--format", choices=["binary", "lines", "csv", "json"], default="binary")
    run.add_argument("--expect-unique", action="store_true")
    run.add_argument("--retries", type=int, default=0)
    run.add_argument("command", nargs=argparse.REMAINDER)
    status = sub.add_parser("status", help="show published artifacts and recent attempts")
    status.add_argument("--job")
    server = sub.add_parser("server", help="serve local job history over HTTP")
    server.add_argument("--port", type=int, default=8765)
    harness = sub.add_parser("demo", help="seed healthy runs, inject a fault and retry")
    harness.add_argument("scenario", choices=SCENARIOS, nargs="?", default="empty-output")
    args = parser.parse_args()
    try:
        if args.action == "server":
            from .api import serve
            if not 0 <= args.port <= 65535:
                parser.error("--port must be between 0 and 65535")
            serve(args.state, args.port)
            return 0
        if args.action == "status":
            emit(status_report(args.state, args.job))
            return 0
        if args.action == "demo":
            return demo(args.state, args.scenario)
        if args.retries < 0:
            parser.error("--retries must be nonnegative")
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        for result in run_job(args.state, args.job, args.artifact, args.format, command,
                              args.retries, args.expect_unique):
            emit(result)
        return int(result["status"] != "GOOD")
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"cronghost: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())

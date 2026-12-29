import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from .detector import compare, measure


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    name TEXT PRIMARY KEY, kind TEXT NOT NULL, current_run TEXT REFERENCES runs(id)
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(name),
    retry_of TEXT REFERENCES runs(id), started_ns INTEGER NOT NULL,
    status TEXT NOT NULL, exit_code INTEGER, duration_ms REAL NOT NULL,
    stdout_bytes INTEGER NOT NULL, stderr_bytes INTEGER NOT NULL,
    artifact_bytes INTEGER, row_count INTEGER, entropy REAL, sha256 TEXT,
    path TEXT, baseline TEXT NOT NULL, reasons TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS job_history ON runs(job, status, started_ns DESC);
"""


def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "history.sqlite3", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    return db


def execute(command, path, attempt):
    env = dict(os.environ, CRONGHOST_ARTIFACT=str(path), CRONGHOST_ATTEMPT=str(attempt))
    args = [arg.replace("{artifact}", str(path)) for arg in command]
    start = time.monotonic_ns()
    errors = []
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            code = subprocess.run(args, env=env, stdout=out, stderr=err).returncode
        except OSError as exc:
            code = None
            errors.append(f"Could not start command: {exc}")
        duration = (time.monotonic_ns() - start) / 1_000_000
        if code not in (0, None):
            errors.append(f"Command exited with {code}")
        return dict(exit_code=code, duration_ms=round(duration, 3),
                    stdout_bytes=out.tell(), stderr_bytes=err.tell()), errors


@contextmanager
def staging_directory(root, run_id):
    stage = root / ("stage-" + run_id)
    stage.mkdir()
    try:
        yield stage
    finally:
        shutil.rmtree(stage)


def run_job(root, job, filename, kind, command, retries=0, unique=False):
    root = Path(root).resolve()
    if not command:
        raise ValueError("Supply a command after --")
    if not filename or Path(filename).name != filename or filename in (".", ".."):
        raise ValueError("--artifact expects a filename inside the private staging directory")
    parent = None
    with closing(connect(root)) as db:
        with db:
            db.execute("INSERT OR IGNORE INTO jobs(name,kind) VALUES (?,?)", (job, kind))
            if db.execute("SELECT kind FROM jobs WHERE name=?", (job,)).fetchone()[0] != kind:
                raise ValueError("Use the existing format for this job or choose a new job name")
        for attempt in range(1, retries + 2):
            run_id = uuid.uuid4().hex
            with staging_directory(root, run_id) as stage:
                path = stage / filename
                started = time.time_ns()
                process, errors = execute(command, path, attempt)
                artifact, invalid = measure(path, kind)
                metrics = {**process, **artifact}
                # Serialize scoring and publication against the latest committed history.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    history = db.execute(
                        "SELECT * FROM runs WHERE job=? AND status='GOOD' ORDER BY rowid DESC LIMIT 20",
                        (job,)).fetchall()
                    baseline, deviations = compare(metrics, history, unique)
                    reasons = errors + invalid + deviations
                    status = "FAILED" if errors else "SILENT_FAILURE" if reasons else "GOOD"
                    stored = None
                    if artifact["sha256"] is not None:
                        bucket = "good" if status == "GOOD" else "quarantine"
                        stored = Path(bucket) / run_id / filename
                        (root / stored).parent.mkdir(parents=True)
                        path.replace(root / stored)
                    result = dict(id=run_id, job=job, retry_of=parent, started_ns=started,
                                  status=status, **metrics, path=str(stored) if stored else None,
                                  baseline=baseline, reasons=reasons)
                    record = {**result, "baseline": json.dumps(baseline), "reasons": json.dumps(reasons)}
                    columns = ", ".join(record)
                    placeholders = ", ".join(":" + key for key in record)
                    db.execute(f"INSERT INTO runs ({columns}) VALUES ({placeholders})", record)
                    if status == "GOOD":
                        db.execute("UPDATE jobs SET current_run=? WHERE name=?", (run_id, job))
            yield result
            if status == "GOOD":
                break
            parent = run_id


def list_jobs(db, job):
    rows = db.execute("""
        SELECT j.name, j.kind, j.current_run, r.path AS published_artifact
        FROM jobs j LEFT JOIN runs r ON r.id=j.current_run
        WHERE (? IS NULL OR j.name=?) ORDER BY j.name""", (job, job))
    return [dict(row) for row in rows]


def list_runs(db, job, collection="runs", limit=20, offset=0):
    condition = {
        "runs": "1",
        "anomalies": "status != 'GOOD'",
        "quarantine": "status != 'GOOD' AND path IS NOT NULL",
    }[collection]
    rows = db.execute(f"""SELECT * FROM runs WHERE (? IS NULL OR job=?) AND {condition}
                          ORDER BY rowid DESC LIMIT ? OFFSET ?""", (job, job, limit, offset))
    history = [dict(row) for row in rows]
    for row in history:
        for key in ("baseline", "reasons"):
            row[key] = json.loads(row[key])
    return history


def status_report(root, job):
    with closing(connect(root)) as db:
        db.execute("BEGIN")
        return dict(jobs=list_jobs(db, job), runs=list_runs(db, job))

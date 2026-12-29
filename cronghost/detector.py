import csv
import hashlib
import json
import math
import statistics
from collections import Counter


def measure(path, kind):
    metrics = dict(artifact_bytes=None, row_count=None, sha256=None, entropy=None)
    if path.is_symlink() or not path.is_file():
        return metrics, ["Expected a regular output file"]

    digest = hashlib.sha256()
    counts = Counter()
    size = lines = 0
    last = b""
    with path.open("rb") as stream:
        while chunk := stream.read(128 * 1024):
            digest.update(chunk)
            counts.update(chunk)
            size += len(chunk)
            lines += chunk.count(b"\n")
            last = chunk[-1:]
    metrics.update(artifact_bytes=size, sha256=digest.hexdigest(),
                   entropy=-sum((n / size) * math.log2(n / size) for n in counts.values()))
    if not size:
        metrics["row_count"] = 0
        return metrics, ["Expected nonempty output, got 0 bytes"]
    if kind == "lines":
        metrics["row_count"] = lines + int(last != b"\n")
    if kind == "csv":
        try:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, strict=True)
                header = next(reader)
                if not header or any(not field.strip() for field in header):
                    raise ValueError("expected named columns")
                rows = 0
                for row in reader:
                    if len(row) != len(header):
                        raise ValueError(f"wrong column count at line {reader.line_num}")
                    rows += 1
                metrics["row_count"] = rows
        except (UnicodeError, csv.Error, ValueError, StopIteration) as exc:
            return metrics, [f"Invalid CSV: {exc}"]
    if kind == "json":
        try:
            with path.open(encoding="utf-8-sig") as stream:
                data = json.load(stream)
            if not isinstance(data, list):
                raise ValueError("expected an array")
            metrics["row_count"] = len(data)
        except (ValueError, RecursionError) as exc:
            return metrics, [f"Invalid JSON: {exc}"]
    return metrics, []


def compare(metrics, history, unique):
    reasons = []
    baseline = {}
    if unique and metrics["sha256"] and any(
        metrics["sha256"] == row["sha256"] for row in history
    ):
        reasons.append("Output hash repeats a recent accepted artifact")
    if len(history) < 3:
        return baseline, reasons
    for key, low, high in (("artifact_bytes", .4, 2.5), ("row_count", .4, 2.5),
                           ("duration_ms", .2, 3)):
        values = [row[key] for row in history if row[key] is not None]
        if not values:
            continue
        median = statistics.median(values)
        baseline[key] = {"median": median,
                         "mad": statistics.median(abs(x - median) for x in values)}
        actual = metrics[key]
        if actual is not None and median > 0 and not low * median <= actual <= high * median:
            reasons.append(f"{key}: expected about {median:g}, got {actual:g}")
    return baseline, reasons

import json
import sqlite3
from contextlib import closing
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .core import connect, list_jobs, list_runs


ROUTES = {"/api/" + name: name for name in ("jobs", "runs", "anomalies", "quarantine")}
DASHBOARD = Path(__file__).with_name("dashboard")


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, database, **kwargs):
        self.database = database
        super().__init__(*args, **kwargs)

    def send_body(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def reply(self, status, data):
        self.send_body(status, json.dumps(data, indent=2).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/" or url.path.startswith("/assets/"):
            # Serve only files shipped with the monitor, never the working directory.
            static = DASHBOARD / "index.html" if url.path == "/" else DASHBOARD / url.path[1:]
            types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
            if (static.resolve().is_relative_to(DASHBOARD.resolve()) and
                    static.suffix in types and static.is_file()):
                return self.send_body(200, static.read_bytes(), types[static.suffix] + "; charset=utf-8")
            return self.reply(404, {"error": "Dashboard resource unavailable"})
        if url.path == "/api":
            return self.reply(200, {"endpoints": list(ROUTES)})
        collection = ROUTES.get(url.path)
        if collection is None:
            return self.reply(404, {"error": "Unknown endpoint"})
        try:
            params = parse_qs(url.query, keep_blank_values=True, max_num_fields=3)
            allowed = {"job"} if collection == "jobs" else {"job", "limit", "offset"}
            if params.keys() - allowed or any(len(v) != 1 for v in params.values()):
                raise ValueError("Unknown or repeated query parameter")
            job = params.get("job", [None])[0]
            limit = int(params.get("limit", ["20"])[0])
            offset = int(params.get("offset", ["0"])[0])
            if not 1 <= limit <= 200 or not 0 <= offset < 2**63:
                raise ValueError("Expected limit from 1 to 200 and a nonnegative 64-bit offset")
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        try:
            with closing(sqlite3.connect(self.database, uri=True)) as db:
                db.row_factory = sqlite3.Row
                rows = (list_jobs(db, job) if collection == "jobs" else
                        list_runs(db, job, collection, limit, offset))
        except sqlite3.Error:
            return self.reply(503, {"error": "Could not read job history"})
        self.reply(200, {collection: rows})


def serve(root, port):
    with closing(connect(root)):
        pass
    database = (root / "history.sqlite3").resolve().as_uri() + "?mode=ro"
    handler = partial(Handler, database=database)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"CronGhost dashboard running at http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

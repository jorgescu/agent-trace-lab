"""Loopback HTTP workbench. Only enrolled, bounded fixtures may run."""

import asyncio
import json
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .catalog import cases, resource_rows
from .evaluation import evaluate, score
from .runtime import run_case
from .storage import Store
from .view import asset, dataset


class Workbench(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db, data):
        self.db_path = db
        self.data = data
        self.recent = deque()
        self.lock = threading.Lock()
        self.active = threading.BoundedSemaphore(2)
        super().__init__(address, Handler)

    def admit(self):
        with self.lock:
            now = time.monotonic()
            while self.recent and self.recent[0] <= now - 60:
                self.recent.popleft()
            if len(self.recent) >= 30 or not self.active.acquire(blocking=False):
                return False
            self.recent.append(now)
            return True


class Handler(BaseHTTPRequestHandler):
    server: Workbench

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def send(self, status, data, mime="application/json"):
        raw = (
            json.dumps(data, ensure_ascii=True, allow_nan=False)
            if mime == "application/json"
            else data
        ).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(raw)

    def local(self):
        hosts = {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        }
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if host not in hosts or origin is not None and origin != f"http://{host}":
            self.send(403, {"error": "local origin required"})
            return False
        return True

    def do_GET(self):
        if not self.local():
            return
        assets = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/app.css": ("app.css", "text/css"),
        }
        if self.path in assets:
            name, mime = assets[self.path]
            self.send(200, asset(name), mime)
        elif self.path == "/api/recordings":
            self.send(200, self.server.data)
        elif self.path == "/healthz":
            self.send(200, {"status": "ready", "provider": "fake", "storage": "sqlite"})
        else:
            self.send(404, {"error": "unknown path"})

    def do_POST(self):
        if not self.local():
            return
        if self.path != "/api/run":
            self.send(404, {"error": "unknown path"})
            return
        if self.headers.get_content_type() != "application/json":
            self.send(415, {"error": "JSON required"})
            return
        try:
            n = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= n <= 512:
                self.send(413, {"error": "invalid length"})
                return

            def unique(pairs):
                data = dict(pairs)
                if len(data) != len(pairs):
                    raise ValueError("duplicate key")
                return data

            req = json.loads(self.rfile.read(n), object_pairs_hook=unique)
            if (
                not isinstance(req, dict)
                or set(req) != {"fixture", "seed"}
                or type(req["seed"]) is not int
                or not 0 <= req["seed"] <= 65535
                or req["fixture"] not in cases()
            ):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            self.send(400, {"error": "invalid fixture request"})
            return
        if not self.server.admit():
            self.send(429, {"error": "run limit reached"})
            return
        try:
            case = cases()[req["fixture"]]
            with closing(Store(self.server.db_path)) as store:
                out = asyncio.run(run_case(store, case, req["seed"]))
                gold = next(
                    r for r in resource_rows("golden.jsonl") if r["id"] == case.id
                )
                result = score(out, store.effects(out.run_id), gold)
            self.send(
                200,
                {
                    "title": case.title,
                    "task": case.task,
                    "trace": out.trace,
                    "result": result,
                    "run_id": out.run_id,
                },
            )
        except sqlite3.Error:
            self.send(503, {"error": "local store unavailable"})
        finally:
            self.server.active.release()


def serve(port, db, recordings=None):
    if not 1 <= port <= 65535 or db == ":memory:":
        raise ValueError("Use a local database file and valid port")
    if recordings:
        raw = json.loads(Path(recordings).read_bytes())
        data = dataset(raw["report"], raw["traces"])
    else:
        with closing(Store(":memory:")) as scratch:
            report, traces = asyncio.run(evaluate(scratch, [12, 13]))
        data = dataset(report, traces)
    with closing(Store(db)):
        pass
    with Workbench(("127.0.0.1", port), db, data) as server:
        print(f"Workbench listening on http://127.0.0.1:{port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0

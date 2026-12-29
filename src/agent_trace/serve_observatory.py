"""Offline static server for the Agent Trace observatory.

Usage (from the agent-trace-lab root):
    python -m agent_trace.serve_observatory [--port 8766]

Serves src/agent_trace/web/observatory.standalone.html on 127.0.0.1 ONLY. No
database, no network egress, no external assets: the standalone HTML embeds
its dataset, the Inspectable Systems stylesheet and the rendering script.
Refuses to start if the standalone file has not been built.

The server is intentionally minimal (stdlib http.server) and single-threaded;
it exists so the observatory can be opened in a browser at
http://127.0.0.1:<port>/ during review. It is not part of the product, and it
does not expose the runtime: everything it serves is already-committed
artifact data.
"""

from __future__ import annotations

import argparse
import http.server
import sys
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
STANDALONE = "observatory.standalone.html"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="agent_trace.serve_observatory")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-open", action="store_true",
                        help="do not attempt to open a browser")
    args = parser.parse_args(argv)

    standalone = WEB / STANDALONE
    if not standalone.exists():
        print(f"BLOCKED: {WEB / STANDALONE} is missing. Run "
              "`python -m agent_trace.build_observatory` first.",
              file=sys.stderr)
        return 2

    class ObservatoryHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            kw.setdefault("directory", str(WEB))
            super().__init__(*a, **kw)

        def do_GET(self):
            # Serve the standalone observatory at the root.
            if self.path in ("/", "/index.html", "/observatory"):
                self.path = "/" + STANDALONE
            return super().do_GET()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

    server = http.server.HTTPServer(("127.0.0.1", args.port),
                                    ObservatoryHandler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Agent Trace observatory serving on {url} (127.0.0.1 only).")
    print("Press Ctrl+C to stop.")
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

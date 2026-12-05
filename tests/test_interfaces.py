import json
import threading
import urllib.error
import urllib.request

from agent_trace.cli import main
from agent_trace.server import Workbench
from agent_trace.storage import verify


def test_cli_sqlite_json_jsonl(tmp_path, capsys):
    db = tmp_path / "store.db"
    trace = tmp_path / "trace.json"
    lines = tmp_path / "trace.jsonl"
    copy = tmp_path / "again.json"
    assert (
        main(["run", "--fixture", "authority", "--db", str(db), "--export", str(lines)])
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                "replay",
                "--db",
                str(db),
                "--run-id",
                receipt["run_id"],
                "--export",
                str(trace),
            ]
        )
        == 0
    )
    assert main(["replay", "--file", str(lines), "--export", str(copy)]) == 0
    assert trace.read_bytes() == copy.read_bytes()
    lines.write_text(lines.read_text().replace("deny_capability", "allow_write"))
    assert main(["replay", "--file", str(lines)]) == 2


def test_http_controls_and_quota(tmp_path):
    with Workbench(
        ("127.0.0.1", 0), str(tmp_path / "serve.db"), {"runs": {}}
    ) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        root = f"http://127.0.0.1:{server.server_port}"

        def request(path="/api/run", body=None, **headers):
            req = urllib.request.Request(
                root + path,
                data=body,
                headers={"Content-Type": "application/json", **headers},
            )
            try:
                r = opener.open(req, timeout=3)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                return r.status, r.read()

        try:
            assert request("/healthz")[0] == 200
            assert request("/api/recordings")[0] == 200 and request("/")[0] == 200
            assert request("/healthz", Host="invalid.test")[0] == 403
            data = b'{"fixture":"retention","seed":13}'
            assert request(body=data, Origin="https://invalid.test")[0] == 403
            assert request(body=b"x" * 513)[0] == 413
            assert request(body=b'{"fixture":"retention","seed":0,"seed":3}')[0] == 400
            assert request(body=b'{"fixture":"retention","seed":false}')[0] == 400
            assert request(body=b"{}", **{"Content-Type": "text/plain"})[0] == 415
            code, raw = request(body=data)
            assert code == 200
            obj = json.loads(raw)
            assert verify(obj["trace"]) == obj["result"]["trace_hash"]
            for _ in range(29):
                assert request(body=data)[0] == 200
            assert request(body=data)[0] == 429
        finally:
            server.shutdown()
            thread.join()

# Operations and reproduction

For local verification use CPython 3.13, the locked runtime dependencies and pytest 8.4.2. Run `python -m pytest -q`. Run the eight-seed evaluation in the README. Compare `(fixture, seed, trace_hash)` across runs. Physical run IDs, elapsed measurements and span IDs may differ.

The local HTTP interface listens on loopback. `GET /healthz` reports readiness. `GET /api/recordings` returns the startup suite with two seeds by default. `POST /api/run` accepts exactly two JSON keys, for example `{"fixture":"lost-receipt","seed":13}`. Valid seeds are integers from 0 to 65535. Requests require a loopback host and matching origin if supplied. The body limit is 512 bytes. Admission allows at most two concurrent executions and 30 starts in a rolling 60 seconds per server process. The hosted release is a single static HTML file. The recorded eight-seed matrix is embedded in that file.

SQLite schema version 1 uses immutable event and effect rows. Use a disposable database for trials. Stop all writers before making a consistent copy or use SQLite's backup API. Start with a new database to reset state. Later schema versions are rejected by this release. A killed process may leave an incomplete run. Replay rejects incomplete chains. Restart with a fresh run ID. Durable simulated writes can survive an interrupted run.

For a distributable wheel, install the pinned build tools from `pyproject.toml` plus `build==1.3.0`, then run `python -m build --wheel --no-isolation`. The HTML works independently of the Python distribution. A consumer who wants to run offline on a fresh machine also needs a platform-compatible Python environment and cached dependencies.

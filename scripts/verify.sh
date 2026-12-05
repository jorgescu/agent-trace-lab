#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .ci-output
case "${1:-core}" in
  core)
    python -m pip install --require-hashes -r ci/requirements.txt
    uv sync --locked
    uv run --frozen ruff check --select E9,F63,F7,F82 src tests
    uv run --frozen mypy --follow-imports=silent --ignore-missing-imports src/agent_trace/contracts.py
    uv run --frozen pytest -q
    uv run --frozen agent-trace eval --suite golden --seeds 12,13,14,15,16,17,18,19 --out .ci-output/results.json
    uv run --frozen python -m build --no-isolation --wheel
    ;;
  *) echo "Unknown verification lane" >&2; exit 64 ;;
esac

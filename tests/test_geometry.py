import json
from pathlib import Path
from runpy import run_path

import pytest

folder = Path(__file__).resolve().parents[1] / "adapters/geometry"
audit = run_path(str(folder / "audit.py"))["audit"]


def test_geometry_proposal_boundary():
    rows = json.loads((folder / "ledger.json").read_text())
    assert audit(rows) == rows[-1]["after"]
    rows[2]["event"] = "transaction.committed"
    rows[2]["after"] = rows[2]["trial"]
    with pytest.raises(ValueError):
        audit(rows)

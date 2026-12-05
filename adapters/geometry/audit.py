"""Audit the deterministic motor example outside the content-free tool ledger."""
import hashlib
import json
import math
import sys

from agent_trace.contracts import Plan, Budget


def require(condition):
    if not condition:
        raise ValueError("Invalid motor ledger")


def audit(rows):
    require(0 < len(rows) <= Budget().calls)
    accepted = None
    allowed = {"create_geometry", "create_snapshot", "inspect_geometry",
               "modify_geometry", "evaluate_constraint", "compare_snapshots",
               "export_artifact"}
    for i, row in enumerate(rows):
        p = Plan.model_validate(row["request"])
        require(p.tool in allowed and row["index"] == i and row["before"] == accepted)
        require((p.tool == "create_geometry") == (accepted is None))
        modify = p.tool == "modify_geometry"
        require(set(p.args) == ({"x"} if modify else set()))
        x = p.args.get("x", 0)
        require(type(x) in (float, int) and math.isfinite(x) and abs(x) <= 12)
        commit = row["event"] == "transaction.committed"
        require(commit or row["event"] == "transaction.rejected")
        if commit and (modify or p.tool == "create_geometry"):
            require(4 - abs(x) > 2.0001 and len(bytes.fromhex(row["trial"])) == 32)
            require([c["status"] for c in row["checks"]] == ["Valid", "Valid"])
            accepted = row["trial"]
        if commit and p.tool == "export_artifact":
            a = row["artifact"]
            require(hashlib.sha256(a["obj"].encode()).hexdigest() == a["hash"])
        require(row["after"] == accepted)
    return accepted


if __name__ == "__main__":
    print(audit(json.load(open(sys.argv[1]))))

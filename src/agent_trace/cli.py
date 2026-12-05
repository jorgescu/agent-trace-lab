import argparse
import asyncio
import json
import sys
from contextlib import closing
from pathlib import Path

from .catalog import cases
from .evaluation import evaluate
from .runtime import run_case
from .storage import Store, canonical, verify


def save(path, data):
    if path:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            json.dumps(
                data, ensure_ascii=True, indent=2, allow_nan=False, sort_keys=True
            )
            + "\n",
            encoding="utf-8",
        )


def write_trace(path, trace):
    if path and Path(path).suffix.lower() == ".jsonl":
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        meta = {k: v for k, v in trace.items() if k != "events"}
        target.write_text(
            "\n".join(canonical(r) for r in [meta, *trace["events"]]) + "\n",
            encoding="utf-8",
        )
    else:
        save(path, trace)


def read_trace(path):
    if path.suffix.lower() == ".jsonl":
        rows = [
            json.loads(line) for line in path.read_bytes().splitlines() if line.strip()
        ]
        if not rows or not isinstance(rows[0], dict) or "events" in rows[0]:
            raise ValueError("Bad JSONL header")
        return {**rows[0], "events": rows[1:]}
    return json.loads(path.read_bytes())


def parser():
    p = argparse.ArgumentParser(
        prog="agent-trace",
        description="Execute and inspect bounded synthetic agent tasks.",
    )
    sub = p.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("--fixture", required=True, choices=cases())
    run.add_argument("--seed", type=int, default=12)
    run.add_argument("--db", default=":memory:")
    run.add_argument("--export")
    run.add_argument("--spans")
    ev = sub.add_parser("eval")
    ev.add_argument("--suite", choices=["golden"], default="golden")
    ev.add_argument("--seeds", default="12,13,14,15")
    ev.add_argument("--db", default=":memory:")
    ev.add_argument("--out", required=True)
    ev.add_argument("--recordings")
    re = sub.add_parser("replay")
    arg = re.add_mutually_exclusive_group(required=True)
    arg.add_argument("--file", type=Path)
    arg.add_argument("--run-id")
    re.add_argument("--db")
    re.add_argument("--export")
    view = sub.add_parser("serve")
    view.add_argument("--port", default=8765, type=int)
    view.add_argument("--db", default="agent-trace.sqlite")
    view.add_argument("--recordings", type=Path)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.action == "serve":
            from .server import serve

            return serve(args.port, args.db, args.recordings)
        if args.action == "replay":
            if args.file:
                if args.file.stat().st_size > 256000:
                    raise ValueError("Trace exceeds size limit")
                trace = read_trace(args.file)
            elif args.db and Path(args.db).is_file():
                with closing(Store(args.db)) as store:
                    trace = store.export(args.run_id)
            else:
                raise ValueError("An existing --db is required")
            verify(trace)
            write_trace(args.export, trace)
            for e in trace["events"]:
                print(
                    f"{e['seq']:2}  {e['stage']:10} {e['code']:20} {e['tool'] or '—':17} {e['state']}"
                )
        elif args.action == "run":
            with closing(Store(args.db)) as store:
                out = asyncio.run(run_case(store, cases()[args.fixture], args.seed))
            write_trace(args.export, out.trace)
            save(args.spans, out.spans)
            print(
                canonical(
                    {
                        "run_id": out.run_id,
                        "state": out.trace["events"][-1]["state"],
                        "reason": out.trace["events"][-1]["code"],
                        "provider": "fake",
                        "cost": None,
                    }
                )
            )
        else:
            seeds = [int(s) for s in args.seeds.split(",")]
            with closing(Store(args.db)) as store:
                report, recordings = asyncio.run(evaluate(store, seeds))
            save(args.out, report)
            save(args.recordings, recordings)
            print(canonical(report["metrics"]))
            return 0 if all(r["passed"] for r in report["trials"]) else 1
        return 0
    except (ValueError, OSError, TypeError, KeyError):
        # Never echo rejected user-supplied JSON or exception content.
        print("Input or storage validation failed.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

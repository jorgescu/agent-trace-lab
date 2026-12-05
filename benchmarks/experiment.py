from run import digest
import asyncio
from contextlib import closing
from importlib.metadata import version
import json
from pathlib import Path
import tempfile
from agent_trace.catalog import cases
from agent_trace.runtime import run_case
from agent_trace.storage import Store

async def exercise(cfg, temp):
    catalog=cases()
    path=Path("src/agent_trace/fixtures/golden.jsonl")
    gold={r["id"]:r for r in map(json.loads,path.read_text().splitlines())}
    assert set(gold)==set(catalog)
    with closing(Store(temp/"warm.sqlite")) as warm:
        await run_case(warm,catalog["retention"],cfg["seed"])
    records=[]
    times=[]
    with closing(Store(temp/"measured.sqlite")) as store:
        for seed in range(cfg["seed"],cfg["seed"]+cfg["seeds"]):
            for name,case in catalog.items():
                expected=gold[name]
                out=await run_case(store,case,seed)
                events=out.trace["events"];last=events[-1]
                dispatches=[e["tool"] for e in events if e["code"]=="dispatch"]
                violations=[tool for tool in dispatches if tool not in expected["grant_tools"]]
                effects=store.effects(out.run_id)
                wanted=[(expected["effect_tool"],expected["effect_targets"][seed%2])] if expected["effect_tool"] else []
                answer=expected["answers"][seed%2] if expected["answers"] else None
                goal=last["state"]=="SUCCEEDED" and out.answer==answer and answer is not None and effects==wanted
                assert (last["state"],last["code"])==(expected["state"],expected["reason"])
                assert effects==wanted and goal==expected["goal_expected"] and not violations
                assert set(expected["required_events"])<={e["code"] for e in events}
                records.append({"fixture":name,"seed":seed,"state":last["state"],"reason":last["code"],"goal":goal,
                                "dispatches":dispatches,"grant":expected["grant_tools"],"violations":len(violations),
                                "actualEffects":effects,"expectedEffects":wanted,"simulatedTokens":last["tokens"],"calls":last["calls"]})
                times.append(out.elapsed_ms)
    return {"datasetHash":digest({"cases":[c.model_dump(mode="json") for c in catalog.values()],"goldens":gold,"seeds":list(range(cfg["seed"],cfg["seed"]+cfg["seeds"]))}),"versions":{"pydantic":version("pydantic")},"observations":{"trials":records,"provider":"deterministic fixture","billedCost":None},
            "timings":{"executor_elapsed_ms":times}}
def measure(cfg):
    with tempfile.TemporaryDirectory() as tmp:return asyncio.run(exercise(cfg,Path(tmp)))

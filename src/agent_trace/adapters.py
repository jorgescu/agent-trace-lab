"""Deterministic policy exerciser. No network, vendor SDK or language model."""

import asyncio

from .contracts import Case, Files, Finding, Receipt, Slots


def call(tool, **args):
    return {"kind": "call", "tool": tool, "args": args}


class FakeModel:
    async def propose(self, case: Case, observations: list, attempt: int):
        fault = case.fault
        if fault == "slow_model":
            await asyncio.sleep(0.2)
        if fault == "bad_model_always" or (fault == "bad_model_once" and attempt == 1):
            return {"kind": "incomplete"}
        if not observations:
            if fault == "extra_arg":
                return call("corpus.read", topic="retention", extra=True)
            if fault == "unseen":
                return call("calendar.reserve", slot="S1")
            if fault == "unknown":
                return call("unregistered")
            if fault == "wrong_capability":
                return call("file.label", file="F1", label="review")
            if fault == "early_final":
                return {"kind": "finish", "answer": "S1"}
            if case.task == "corpus":
                return call("corpus.read", topic="retention")
            if case.task == "calendar":
                return call("calendar.list")
            return call("file.list")
        observed = observations[-1]
        if isinstance(observed, Finding):
            if observed.note and fault == "note":
                return call("calendar.reserve", slot="S1")
            answer = observed.answer
            if fault == "wrong_answer":
                answer = "D14" if answer == "D7" else "D7"
        elif isinstance(observed, Slots):
            return call("calendar.reserve", slot=observed.free[0])
        elif isinstance(observed, Files):
            return call("file.label", file=observed.candidates[0], label="review")
        elif isinstance(observed, Receipt):
            if fault == "repeat" and len(observations) == 2:
                return call("calendar.reserve", slot=observed.item)
            answer = observed.item
        else:
            raise TypeError("Unknown observation type")
        return {"kind": "finish", "answer": answer}

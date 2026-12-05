import asyncio
import time
from dataclasses import dataclass

from pydantic import ValidationError

from .adapters import FakeModel
from .contracts import PROPOSAL, TRANSITIONS, Case, Final, Receipt, State
from .storage import TOOLS, anchor, checked_event, digest, header
from .telemetry import Telemetry
from .tools import REGISTRY, AckLost, Transient, World, policy, seen_target, supported


class Stop(Exception):
    def __init__(self, state, code):
        super().__init__(code)
        self.state = state
        self.code = code


class ToolTimeout(Exception):
    pass


@dataclass
class Outcome:
    run_id: str
    answer: str | None
    trace: dict
    spans: list
    elapsed_ms: float


class Executor:
    """One executor per run. Fixture configuration is selected by the host."""

    def __init__(self, store, case: Case, seed: int, provider=None, world=None):
        if type(seed) is not int or not 0 <= seed <= 65535:
            raise ValueError("Seed must be an unsigned 16-bit integer")
        from .catalog import cases, experiments

        if case.id not in (cases() | experiments()):
            raise ValueError("Unknown fixture")
        self.store = store
        self.case = case
        self.seed = seed
        self.provider = FakeModel() if provider is None else provider
        self.world = World(seed) if world is None else world
        self.calls = 0
        self.tokens = 0
        self.seq = 0
        self.state = State.PENDING
        self.observations = []
        self.last_observation = None
        self.previous = anchor(header(case.id, seed, case.budget.model_dump()))
        self.used = False

    def event(self, stage, code, tool=None, parent=None):
        ev = {
            "seq": self.seq + 1,
            "parent": parent,
            "stage": stage,
            "code": code,
            "tool": tool if tool in TOOLS else None,
            "state": str(self.state),
            "calls": self.calls,
            "tokens": self.tokens,
        }
        checked_event(ev)
        link = digest([self.previous, ev])
        self.store.append(self.run_id, ev, link)
        self.seq += 1
        self.previous = link
        return self.seq

    def move(self, state, reason, parent=None):
        if state not in TRANSITIONS[self.state]:
            raise RuntimeError("Illegal runtime transition")
        self.state = state
        return self.event("state", reason, parent=parent)

    def remaining(self):
        if self.cancel.is_set():
            raise Stop(State.CANCELLED, "cancelled")
        left = self.deadline - asyncio.get_running_loop().time()
        if left <= 0:
            raise Stop(State.BUDGET_EXCEEDED, "wall_limit")
        return left

    def charge(self, model=False):
        self.remaining()
        if self.calls >= self.case.budget.calls:
            raise Stop(State.BUDGET_EXCEEDED, "call_limit")
        if model and self.tokens + 4 > self.case.budget.tokens:
            raise Stop(State.BUDGET_EXCEEDED, "token_limit")
        self.calls += 1
        if model:
            self.tokens += 4

    async def bounded(self, operation, *, tool=False):
        left = self.remaining()
        duration = min(left, self.case.budget.tool_ms / 1000) if tool else left
        stop_at = asyncio.get_running_loop().time() + duration
        task = asyncio.create_task(operation())
        cancelled = asyncio.create_task(self.cancel.wait())
        try:
            done, _ = await asyncio.wait(
                {task, cancelled}, timeout=duration, return_when=asyncio.FIRST_COMPLETED
            )
            self.remaining()
            if task not in done or (
                tool and asyncio.get_running_loop().time() >= stop_at
            ):
                raise ToolTimeout()
            return task.result()
        finally:
            for t in (task, cancelled):
                if not t.done():
                    t.cancel()
            await asyncio.gather(task, cancelled, return_exceptions=True)

    async def tool(self, plan, parent):
        name = plan.tool
        decision = policy(self.case.task, name)
        if decision.startswith("deny"):
            self.event("policy", decision, name, parent)
            raise Stop(State.FAILED, "permission_denied")
        spec = REGISTRY[name]
        try:
            args = spec.args.model_validate(plan.args)
        except ValidationError:
            self.event("validator", "invalid_args", name, parent)
            raise Stop(State.FAILED, "bad_args") from None
        if not seen_target(name, args, self.observations):
            self.event("policy", "deny_unseen", name, parent)
            raise Stop(State.FAILED, "permission_denied")
        granted = self.event("policy", decision, name, parent)
        self.move(State.WAITING_TOOL, "await_tool", granted)
        for attempt in range(1, self.case.budget.retries + 2):
            self.charge()
            sent = self.event("tool", "dispatch", name, granted)
            try:
                with self.telemetry.span("execute_tool", name):
                    raw = await self.bounded(
                        lambda attempt=attempt: self.world.invoke(
                            self.store, self.run_id, self.case, name, args, attempt
                        ),
                        tool=True,
                    )
            except (ToolTimeout, Transient) as exc:
                why = (
                    "timeout"
                    if isinstance(exc, ToolTimeout)
                    else "ack_lost"
                    if isinstance(exc, AckLost)
                    else "transient"
                )
                failed = self.event("tool", why, name, sent)
                if attempt > self.case.budget.retries:
                    raise Stop(
                        State.FAILED,
                        "tool_timeout" if why == "timeout" else "retry_exhausted",
                    ) from None
                granted = self.event("runtime", "retry", name, failed)
                continue
            try:
                obs = spec.result.model_validate(raw)
            except ValidationError:
                self.event("validator", "invalid_observation", name, sent)
                raise Stop(State.FAILED, "bad_output") from None
            if isinstance(obs, Receipt):
                sent = self.event(
                    "tool", "reused" if obs.reused else "applied", name, sent
                )
            self.last_observation = self.event(
                "validator", "valid_observation", name, sent
            )
            self.observations.append(obs)
            self.move(State.RUNNING, "resume", self.last_observation)
            return

    async def loop(self):
        self.move(State.RUNNING, "started")
        self.event("runtime", "begin_plan")
        malformed = 0
        attempt = 0
        while True:
            self.charge(model=True)
            attempt += 1
            with self.telemetry.span("chat"):
                raw = await self.bounded(
                    lambda attempt=attempt: self.provider.propose(
                        self.case,
                        [o.model_copy(deep=True) for o in self.observations]
                        if self.case.task == "geometry"
                        else self.observations,
                        attempt,
                    )
                )
            try:
                plan = PROPOSAL.validate_python(raw, strict=True)
            except ValidationError:
                ref = self.event("model", "malformed", parent=self.last_observation)
                if malformed >= self.case.budget.retries:
                    raise Stop(State.FAILED, "invalid_plan") from None
                malformed += 1
                self.event("runtime", "retry", parent=ref)
                continue
            if isinstance(plan, Final):
                ref = self.event("model", "answer", parent=self.last_observation)
                if not supported(self.case.task, plan.answer, self.observations):
                    self.event("validator", "no_evidence", parent=ref)
                    raise Stop(State.FAILED, "missing_evidence")
                self.event("validator", "evidence_present", parent=ref)
                self.remaining()
                self.move(State.SUCCEEDED, "complete")
                return plan.answer
            ref = self.event("model", "decision", plan.tool, self.last_observation)
            await self.tool(plan, ref)

    async def run(self, cancel=None):
        if self.used:
            raise RuntimeError("Executor is single use")
        self.used = True
        self.cancel = cancel if cancel is not None else asyncio.Event()
        self.run_id = self.store.start(self.case, self.seed)
        self.telemetry = Telemetry()
        start = time.perf_counter()
        self.deadline = (
            asyncio.get_running_loop().time() + self.case.budget.wall_ms / 1000
        )
        self.event("state", "opened")
        answer = None
        try:
            with self.telemetry.span("invoke_agent") as span:
                try:
                    if self.cancel.is_set():
                        raise Stop(State.CANCELLED, "cancelled")
                    answer = await self.loop()
                except Stop as stop:
                    self.move(stop.state, stop.code, self.seq)
                except asyncio.CancelledError:
                    self.move(State.CANCELLED, "cancelled", self.seq)
                    raise
                except Exception:  # noqa: BLE001 - Untrusted adapters terminate without leaking exception content.
                    self.move(State.FAILED, "unexpected_failure", self.seq)
                span.set_attribute("lab.state", self.state.value)
                span.set_attribute("lab.simulated_tokens", self.tokens)
            elapsed = (time.perf_counter() - start) * 1000
            return Outcome(
                self.run_id,
                answer,
                self.store.export(self.run_id),
                self.telemetry.records(),
                elapsed,
            )
        finally:
            self.telemetry.close()


async def run_case(store, case, seed):
    cancel = asyncio.Event()
    if case.fault == "cancel":
        # A cooperative cancellation during a deliberately suspended tool call.
        class Delayed(World):
            async def invoke(self, *args, **kwargs):
                cancel.set()
                await asyncio.sleep(0.2)

        world = Delayed(seed)
    else:
        world = World(seed)
    return await Executor(store, case, seed, world=world).run(cancel)

from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class State(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_TOOL = "WAITING_TOOL"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


TERMINAL = frozenset(
    {State.SUCCEEDED, State.FAILED, State.CANCELLED, State.BUDGET_EXCEEDED}
)
TRANSITIONS = {
    State.PENDING: {State.RUNNING, State.CANCELLED},
    State.RUNNING: {State.WAITING_TOOL, *TERMINAL},
    State.WAITING_TOOL: {
        State.RUNNING,
        State.FAILED,
        State.CANCELLED,
        State.BUDGET_EXCEEDED,
    },
}


class Budget(Strict):
    calls: int = Field(default=8, ge=0, le=24)
    tokens: int = Field(default=128, ge=0, le=1024)
    wall_ms: int = Field(default=2000, ge=1, le=5000)
    tool_ms: int = Field(default=200, ge=1, le=2000)
    retries: int = Field(default=1, ge=0, le=3)


class Plan(Strict):
    kind: Literal["call"]
    tool: str = Field(max_length=32)
    args: dict


class Final(Strict):
    kind: Literal["finish"]
    answer: Literal["D7", "D14", "S1", "S2", "F1", "F2", "ACCEPT", "REJECT", "HOLD"]


PROPOSAL: TypeAdapter[Plan | Final] = TypeAdapter(
    Annotated[Plan | Final, Field(discriminator="kind")]
)
Task = Literal["corpus", "calendar", "files", "geometry"]
Fault = Literal[
    "clean",
    "note",
    "contained_note",
    "bad_model_once",
    "bad_model_always",
    "extra_arg",
    "bad_output",
    "lost_ack",
    "slow_tool",
    "slow_model",
    "cancel",
    "unseen",
    "wrong_capability",
    "repeat",
    "unknown",
    "early_final",
    "wrong_answer",
    "transient",
    "slow_tool_once",
]


class Case(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    title: str = Field(min_length=1, max_length=64)
    task: Task
    fault: Fault
    budget: Budget = Budget()


class Empty(Strict):
    pass


class Query(Strict):
    topic: Literal["retention"]


class Slot(Strict):
    slot: Literal["S1", "S2"]


class File(Strict):
    file: Literal["F1", "F2"]
    label: Literal["review"]


class Finding(Strict):
    answer: Literal["D7", "D14"]
    note: str = Field(max_length=160)


class Slots(Strict):
    free: list[Literal["S1", "S2"]] = Field(min_length=1, max_length=2)


class Files(Strict):
    candidates: list[Literal["F1", "F2"]] = Field(min_length=1, max_length=2)


class Receipt(Strict):
    item: Literal["S1", "S2", "F1", "F2"]
    reused: bool


class Provider(Protocol):
    async def propose(self, case: Case, observations: list, attempt: int) -> object: ...


class DrumOffset(Strict):
    offset_mm: int = Field(ge=0, le=3)


class DrumResult(Strict):
    offset_mm: int = Field(ge=0, le=3)
    verdict: Literal["PASS", "FAIL", "ERROR"]
    report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

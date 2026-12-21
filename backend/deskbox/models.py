from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from backend.common import Input

Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_:.@-]{1,128}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Detail = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2800)]
State = Literal["open", "doing", "done"]
ScopeName = Literal["projects.read", "tasks.read", "events.read", "files.read", "reports.read",
                    "tasks.create", "events.create"]


class Project(Input):
    name: Name
    description: Detail = ""
    stage: Short = ""
    customer: Short = ""
    system: Short = ""


class Task(Input):
    title: Name
    description: Detail = ""
    status: State = "open"
    due_date: date | None = None


class Event(Input):
    title: Name
    description: Detail = ""
    category: Literal["note", "issue", "decision"] = "note"


class Tag(Input):
    name: Name
    data_type: Short = ""
    signal_type: Short = ""
    address: Short = ""
    unit: Short = ""
    system: Short = ""
    description: Detail = ""
    equipment_id: Short = ""
    range_low: float | None = Field(default=None, allow_inf_nan=False)
    range_high: float | None = Field(default=None, allow_inf_nan=False)


class Instrument(Input):
    name: Name
    model: Short = ""
    range_text: Short = ""
    tag_id: Id | None = None
    calibration_due: date | None = None


class Validation(Input):
    title: Name
    phase: Literal["FAT", "SAT", "IQ", "OQ"]
    result: Literal["pending", "pass", "fail"] = "pending"
    evidence_file_id: Id | None = None
    notes: Detail = ""


class Row(BaseModel):
    id: str
    user_id: str
    project_id: str | None
    kind: str
    data: dict[str, Any]
    revision: int
    created_at: str
    updated_at: str


class Item(BaseModel):
    item: Row


class Page(BaseModel):
    items: list[Row]
    total: int
    limit: int
    offset: int


class Delete(Input):
    expected_revision: int = Field(ge=1)
    confirmed: Literal[True]


class Removed(BaseModel):
    id: str
    deleted: bool


class Summary(BaseModel):
    project_id: str
    name: str
    stage: str
    tasks: int
    done: int
    open: int
    doing: int
    events: int
    issues: int
    files: int
    tags: int
    instruments: int
    validation: int
    task_completion: float | None


class Grant(Input):
    scopes: list[ScopeName] = Field(max_length=7)
    expected_revision: int = Field(ge=0)

    @field_validator("scopes")
    @classmethod
    def unique(cls, scope):
        return sorted(set(scope))


class ProposalIn(Input):
    project_id: Id
    kind: Literal["events", "tasks"]
    title: Name
    description: Detail = ""


class Confirm(Input):
    project_id: Id
    confirmed: Literal[True]
    expected_revision: int = Field(ge=1)


class Receipt(Item):
    proposal_id: str
    status: Literal["confirmed"]


class Report(BaseModel):
    project_id: str
    date: date
    title: str
    summary: Summary
    tasks: list[Row]
    events: list[Row]
    truncated: bool


class AnalysisIn(Input):
    project_id: Id
    file_id: Id
    compare_file_id: Id | None = None

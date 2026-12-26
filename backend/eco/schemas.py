"""ECO v1 routes share these models with the node's transactional patch validator."""
from datetime import date, datetime, timezone
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StringConstraints,
    field_validator, model_validator,
)

from backend.upstream.memory_text import normalized
from backend.upstream.settings import Input, TaskReminderDetails

MemoryType = Literal["session", "long_term", "preference", "life_event", "schedule",
                     "task", "knowledge", "project", "device"]
Scope = Literal["private", "model_context"]
Repeat = Literal["daily", "weekly"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
RecordId = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")]
Revision = Annotated[int, Field(strict=True, ge=1)]
Importance = Annotated[int, Field(ge=1, le=5)]
Confidence = Annotated[float, Field(ge=0, le=1)]


class LegacyOrigin(Input):
    namespace: RecordId
    record_id: RecordId
    source: str = Field(max_length=80)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class MemoryData(Input):
    type: MemoryType = "long_term"
    content: Text
    summary: str = Field(default="", max_length=500)
    tags: list[Tag] = Field(default_factory=list, max_length=16)
    importance: Importance = 3
    confidence: Confidence = 1
    permission_scope: Scope = "private"
    sensitive: StrictBool = False
    active: StrictBool = True
    expires_at: AwareDatetime | None = None
    project_ref: RecordId | None = None

    @field_validator("tags")
    @classmethod
    def unique_tags(cls, values):
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def verify(self):
        if not normalized(self.content):
            raise ValueError("记忆正文需要有效文字")
        if (self.type == "project") != (self.project_ref is not None):
            raise ValueError("工程记忆需要明确的项目编号")
        if self.type == "session" and self.expires_at is None:
            raise ValueError("短期记忆需要设置过期时间")
        return self


class MemoryCreate(MemoryData):
    confirmed: Literal[True]


class MemoryPatch(Input):
    revision: Revision
    content: Text | None = None
    summary: str | None = Field(default=None, max_length=500)
    tags: list[Tag] | None = Field(default=None, max_length=16)
    importance: Importance | None = None
    confidence: Confidence | None = None
    permission_scope: Scope | None = None
    sensitive: StrictBool | None = None
    active: StrictBool | None = None
    expires_at: AwareDatetime | None = None


class SuggestInput(Input):
    text: Text


class Suggestion(BaseModel):
    proposed: bool
    type: MemoryType | None = None
    content: str | None = None
    reason: str


class TaskData(TaskReminderDetails):
    """The Alpha validation normalizes remind_at to UTC and checks recurring zones."""
    reminder_repeat: Repeat | None = Field(default=None, alias="repeat")
    reminder_timezone: str | None = Field(default=None, alias="timezone", max_length=80)
    paused: StrictBool = False
    completed: StrictBool = False


class ReminderData(TaskData):
    remind_at: AwareDatetime


class TaskPatch(Input):
    revision: Revision
    title: Title | None = None
    notes: str | None = Field(default=None, max_length=2000)
    due_on: date | None = None
    completed: StrictBool | None = None
    remind_at: AwareDatetime | None = None
    repeat: Repeat | None = None
    timezone: str | None = Field(default=None, max_length=80)
    paused: StrictBool | None = None


class ReminderAck(Input):
    revision: Revision
    occurrence_id: str = Field(min_length=1, max_length=240)


class NotificationItem(BaseModel):
    id: str
    kind: Literal["tasks", "reminders"]
    title: str
    revision: Revision
    occurrence_id: str
    occurrence_at: AwareDatetime
    next_at: AwareDatetime | None


class Notifications(BaseModel):
    items: list[NotificationItem]
    evaluated_at: AwareDatetime
    total: int


class MemoryDoc(MemoryData):
    source: str
    embedding_reference: str | None = None
    origin: LegacyOrigin | None = None


class TaskDoc(TaskData):
    source: str = "manual"
    origin: LegacyOrigin | None = None
    last_ack_at: AwareDatetime | None = None


Doc = TypeVar("Doc")


class Row(BaseModel, Generic[Doc]):
    id: str
    kind: str
    user_id: str
    project_id: str | None = None
    revision: Revision
    created_at: AwareDatetime
    updated_at: AwareDatetime
    data: Doc


class Page(BaseModel, Generic[Doc]):
    items: list[Row[Doc]]
    total: int
    offset: int
    limit: int


class Single(BaseModel, Generic[Doc]):
    item: Row[Doc]


class Queued(BaseModel):
    queued: Literal[True]
    queue_id: str
    status: Literal["pending"]


class Deleted(BaseModel):
    deleted: Literal[True]


def now() -> datetime:
    return datetime.now(timezone.utc)

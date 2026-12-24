"""V5 只增量导入到全新项目。每条记录可独立安全重试。"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator

from backend.auth import Principal, current_user
from backend.common import Input
from .models import Id, Project, Tag
from .service import derive_key, operate

router = APIRouter(prefix="/api/v1/deskbox/import", tags=["DeskBox V5 导入"])
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class NativeTag(Tag):
    id: str = Field(pattern=r"^[a-fA-F0-9]{32}$")
    native_revision: int = Field(ge=1)
    equipment_id: str = Field(default="", max_length=200)
    range_low: float | None = Field(default=None, allow_inf_nan=False)
    range_high: float | None = Field(default=None, allow_inf_nan=False)


class Batch(Input):
    project_id: Id
    project: Project
    ledger_sha256: Digest
    tags: list[NativeTag] = Field(max_length=64)
    confirmed: Literal[True]

    @model_validator(mode="after")
    def unique_tags(self):
        if len({tag.id for tag in self.tags}) != len(self.tags):
            raise ValueError("批次中存在重复的原项目 TagId")
        return self


class ImportReceipt(BaseModel):
    project_id: str
    tag_ids: list[str]
    source_sha256: str


@router.post("/deskbox-v5", response_model=ImportReceipt)
async def import_batch(body: Batch, request: Request, user: Principal = Depends(current_user)):
    provenance = {"native_project_id": body.project_id, "native_ledger_sha256": body.ledger_sha256, "origin": "deskbox-v5"}
    # An unrelated or different snapshot with the same native ID is a conflict, including on retry.
    await operate(request, user, "projects", None, "create", id=body.project_id,
                  data={**body.project.model_dump(mode="json"), **provenance},
                  key=derive_key("v5-import-project", user.id, body.project_id))
    ids = []
    for tag in body.tags:
        values = tag.model_dump(mode="json", exclude={"id"})
        row = await operate(request, user, "tags", body.project_id, "create", id=tag.id,
                            data={**values, **provenance},
                            key=derive_key("v5-import-tag", user.id, body.project_id, tag.id))
        ids.append(row["item"]["id"])
    return {"project_id": body.project_id, "tag_ids": ids, "source_sha256": body.ledger_sha256}

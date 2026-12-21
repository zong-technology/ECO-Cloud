import asyncio
import base64
import hashlib
import json
import os
import shutil
import struct
import tempfile
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, Field, StringConstraints, field_validator
from starlette.responses import StreamingResponse

from backend.auth import Principal, current_user
from backend.common import ApiError, Input, ROOT
from .models import AnalysisIn, Id, Item, Page
from .service import derive_key, operate, project_row, write_key

router = APIRouter(prefix="/api/v1/deskbox", tags=["DeskBox 工程资料与解析"])
Who = Depends(current_user)
CHUNK = 65536
MAX_FILE = 32 * 1024 * 1024
MAX_ANALYSIS = 2 * 1024 * 1024
FORMATS = {".fhx", ".aml", ".scl", ".udt", ".csv", ".xml"}
MEDIA = {
    ".csv": "text/csv", ".tsv": "text/tab-separated-values", ".xml": "application/xml",
    ".fhx": "text/plain", ".scl": "text/plain", ".udt": "text/plain", ".aml": "application/xml",
    ".st": "text/plain", ".l5x": "application/xml", ".txt": "text/plain", ".md": "text/markdown",
    ".json": "application/json", ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
Name = Annotated[str, StringConstraints(min_length=1, max_length=150)]


class Upload(Input):
    project_id: Id
    name: Name
    size: int = Field(ge=0, le=MAX_FILE)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    supersedes: Id | None = None

    @field_validator("name")
    @classmethod
    def allowed_name(cls, name):
        if any(c in "/\\:" or ord(c) < 32 for c in name) or Path(name).suffix.lower() not in MEDIA:
            raise ValueError("文件名或格式未获准")
        return name


class UploadState(BaseModel):
    upload_id: str
    offset: int
    chunk_size: int
    size: int | None = None


class Offset(BaseModel):
    offset: int


class Aborted(BaseModel):
    aborted: bool
    id: str


async def begin(request, user, body, key):
    data = body.model_dump(exclude={"project_id", "supersedes"})
    data.update(version=1, content_type=MEDIA[Path(body.name).suffix.lower()])
    if body.supersedes:
        old = (await operate(request, user, "files", body.project_id, "get", id=body.supersedes))["item"]
        data.update(supersedes=old["id"], document_id=old["data"].get("document_id") or old["id"],
                    version=old["data"].get("version", 1) + 1)
    return await operate(request, user, "files", body.project_id, "file_begin", data=data, key=key)


@router.post("/files/uploads", response_model=UploadState)
async def begin_upload(body: Upload, request: Request, user: Principal = Who):
    return await begin(request, user, body, write_key(request))


@router.get("/files/uploads/{upload_id}", response_model=UploadState)
async def upload_status(upload_id: Id, project_id: Id, request: Request, user: Principal = Who):
    return await operate(request, user, "files", project_id, "file_stat", id=upload_id)


@router.put("/files/uploads/{upload_id}", response_model=Offset)
async def upload_chunk(upload_id: Id, project_id: Id, request: Request, offset: int = Query(ge=0),
                       chunk: bytes = Body(media_type="application/octet-stream", min_length=1, max_length=CHUNK),
                       user: Principal = Who):
    return await operate(request, user, "files", project_id, "file_chunk", id=upload_id, offset=offset,
                         chunk=base64.b64encode(chunk).decode(), key=write_key(request))


@router.post("/files/uploads/{upload_id}/finish", response_model=Item)
async def finish_upload(upload_id: Id, project_id: Id, request: Request, user: Principal = Who):
    return await operate(request, user, "files", project_id, "file_finish", id=upload_id, key=write_key(request))


@router.delete("/files/uploads/{upload_id}", response_model=Aborted)
async def cancel_upload(upload_id: Id, project_id: Id, request: Request, user: Principal = Who):
    return await operate(request, user, "files", project_id, "file_abort", id=upload_id, key=write_key(request))


@router.get("/files", response_model=Page)
async def files(project_id: Id, request: Request, q: str = Query("", max_length=300),
                limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
                document_id: Id | None = None, user: Principal = Who):
    filters = {"document_id": document_id} if document_id else {}
    return await operate(request, user, "files", project_id, "list", q=q, filter=filters, limit=limit, offset=offset)


@router.post("/files", response_model=Item, openapi_extra={"requestBody": {
    "required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
async def upload(project_id: Id, name: Name, request: Request, supersedes: Id | None = None, user: Principal = Who):
    await project_row(request, user, project_id)
    try:
        name = Upload.allowed_name(name)
    except ValueError:
        raise ApiError(415, "FILE_TYPE", "文件名或格式未获准") from None
    key = write_key(request) or uuid4().hex
    fingerprint = hashlib.sha256()
    total = 0
    # The resumable route needs no spool. The simple browser route computes its digest before opening the upload.
    with tempfile.SpooledTemporaryFile(max_size=2 * CHUNK) as saved:
        async for block in request.stream():
            total += len(block)
            if total > min(MAX_FILE, request.app.state.config.max_body):
                raise ApiError(413, "FILE_SIZE", "单次请求超出限额，请改用分块上传")
            fingerprint.update(block)
            saved.write(block)
        body = Upload(project_id=project_id, name=name, size=total, sha256=fingerprint.hexdigest(), supersedes=supersedes)
        start = await begin(request, user, body, derive_key(key, "begin"))
        saved.seek(0)
        offset = 0
        while part := saved.read(start["chunk_size"]):
            await operate(request, user, "files", project_id, "file_chunk", id=start["upload_id"], offset=offset,
                          chunk=base64.b64encode(part).decode(), key=derive_key(key, "chunk", offset))
            offset += len(part)
    return await operate(request, user, "files", project_id, "file_finish", id=start["upload_id"], key=derive_key(key, "finish"))


async def blob(request, user, row):
    size = row["data"]["size"]
    offset = 0
    actual = hashlib.sha256()
    while offset < size:
        result = await operate(request, user, "files", row["project_id"], "file_read", id=row["id"], offset=offset, length=CHUNK)
        part = base64.b64decode(result["chunk"], validate=True)
        if result["next_offset"] != offset + len(part) or not part or result["size"] != size:
            raise ApiError(503, "FILE_INTEGRITY", "数据节点返回了不一致的文件块")
        actual.update(part)
        offset += len(part)
        yield part
    if row["data"]["sha256"] != actual.hexdigest():
        raise ApiError(503, "FILE_INTEGRITY", "文件内容的校验值与索引不符")


@router.get("/files/{file_id}/download", response_class=StreamingResponse, responses={200: {
    "description": "授权原件，响应头含 SHA-256", "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
async def download(file_id: Id, project_id: Id, request: Request, user: Principal = Who):
    row = (await operate(request, user, "files", project_id, "get", id=file_id))["item"]
    meta = row["data"]
    return StreamingResponse(blob(request, user, row), media_type="application/octet-stream", headers={
        "Content-Length": str(meta["size"]), "X-Content-SHA256": meta["sha256"], "Cache-Control": "private, no-store",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(meta["name"], safe=""), "X-Content-Type-Options": "nosniff"})


def reader_command():
    assembly = Path(os.getenv("DESKBOX_READER", str(ROOT / "local-agent/bin/Release/net8.0/DeskBox.Reader.dll")))
    host = shutil.which(os.getenv("DESKBOX_DOTNET", "dotnet"))
    if not assembly.is_file() or not host:
        raise ApiError(503, "READER_UNAVAILABLE", "工程解析器未安装，请构建 .NET 8 DeskBox.Reader")
    return [host, str(assembly.resolve())]


async def analyze_files(request, user, body):
    command = reader_command()
    names, sources, content = [], [], []
    ids = [body.file_id] if body.compare_file_id is None else [body.file_id, body.compare_file_id]
    for file_id in ids:
        row = (await operate(request, user, "files", body.project_id, "get", id=file_id))["item"]
        meta = row["data"]
        if Path(meta["name"]).suffix.lower() not in FORMATS:
            raise ApiError(415, "ANALYSIS_TYPE", "解析器接受 FHX、SCL、UDT、IO CSV、SimaticML 和 CAx AML 导出")
        if meta["size"] > MAX_ANALYSIS:
            raise ApiError(413, "ANALYSIS_SIZE", "单份解析输入上限为 2 MiB")
        names.append(meta["name"])
        sources.append({"file_id": file_id, "name": meta["name"], "sha256": meta["sha256"]})
        content.append(b"".join([chunk async for chunk in blob(request, user, row)]))
    compare = len(ids) == 2
    stdin = b"".join(struct.pack("!I", len(data)) + data for data in content) if compare else content[0]
    process = await asyncio.create_subprocess_exec(*command, "--compare-stdin" if compare else "--stdin", *names,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(stdin), 15.0)
    except TimeoutError:
        raise ApiError(504, "READER_TIMEOUT", "工程解析超时，未保存结果") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode or len(stdout) > 32000:
        raise ApiError(422, "ANALYSIS_FAILED", "导出格式、对象或结果大小不符合解析条件")
    parsed = json.loads(stdout)
    if (not compare and parsed["sha256"] != sources[0]["sha256"]) or (compare and
            (parsed["before_sha256"] != sources[0]["sha256"] or parsed["after_sha256"] != sources[1]["sha256"])):
        raise ApiError(503, "READER_INTEGRITY", "解析回执与源文件不匹配")
    return {"mode": "compare" if compare else "analyze", "sources": sources, **parsed}


@router.post("/analysis", response_model=Item)
async def analyze(body: AnalysisIn, request: Request, user: Principal = Who):
    # Admit at most one CPU-heavy parser per gateway worker, including inbound materialisation.
    gate = getattr(request.app.state, "analysis_gate", None)
    if gate is None:
        gate = request.app.state.analysis_gate = asyncio.Semaphore(1)
    if gate.locked():
        raise ApiError(429, "READER_BUSY", "已有工程资料正在解析，请稍后重试")
    async with gate:
        data = await analyze_files(request, user, body)
        return await operate(request, user, "analysis", body.project_id, "create", data=data, key=write_key(request))


@router.get("/analysis", response_model=Page)
async def analyses(project_id: Id, request: Request, limit: int = Query(100, ge=1, le=1000),
                   offset: int = Query(0, ge=0), user: Principal = Who):
    return await operate(request, user, "analysis", project_id, "list", order="newest", limit=limit, offset=offset)

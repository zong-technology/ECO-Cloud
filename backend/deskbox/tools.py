"""Project-bound, read-only MCP tools. Each invocation resolves the current human identity."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, ValidationError

from backend.auth import Principal, current_user
from backend.common import ApiError, Input
from .models import Id
from .service import operate, summary

router = APIRouter(prefix="/api/v1/deskbox", tags=["DeskBox 只读工程工具"])
Who = Depends(current_user)
MCP_VERSION = "2025-03-26"
TOOLS = {
    "project_summary": "从当前项目记录计算任务进度和工程台账数量",
    "project_tasks": "查询当前项目任务",
    "open_issues": "查询当前项目记录为问题的工程事件",
    "search_tags": "按位号、地址或描述查找当前项目的 Tag",
    "search_files": "查找当前项目已登记的文件名称与来源元数据",
    "validation_checklist": "查询当前项目待执行验证检查项",
}
ToolName = Literal["project_summary", "project_tasks", "open_issues", "search_tags", "search_files", "validation_checklist"]


class Arguments(Input):
    project_id: Id
    confirmed: Literal[True]
    q: str = Field(default="", max_length=200)
    limit: int = Field(default=30, ge=1, le=100)


class Call(Arguments):
    tool: ToolName


class Definition(BaseModel):
    name: str
    description: str
    inputSchema: dict[str, Any]
    annotations: dict[str, bool]


class Registry(BaseModel):
    items: list[Definition]


class ToolResult(BaseModel):
    tool: str
    project_id: str
    result: dict[str, Any]


class Message(Input):
    jsonrpc: Literal["2.0"]
    id: int | str | None = None
    method: str = Field(max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)


def definitions():
    return [Definition(name=name, description=description, inputSchema=Arguments.model_json_schema(),
                       annotations={"readOnlyHint": True, "openWorldHint": False}) for name, description in TOOLS.items()]


async def invoke(request, user, tool, args):
    if tool not in TOOLS:
        raise ApiError(403, "TOOL_DENIED", "此工具未在工程只读白名单内")
    if tool == "project_summary":
        result = (await summary(request, user, args.project_id)).model_dump(mode="json")
    else:
        kind, filters = {
            "project_tasks": ("tasks", {}), "open_issues": ("events", {"category": "issue"}),
            "search_tags": ("tags", {}), "search_files": ("files", {}),
            "validation_checklist": ("validation", {"result": "pending"}),
        }[tool]
        result = await operate(request, user, kind, args.project_id, "list", q=args.q, filter=filters, limit=args.limit)
    return ToolResult(tool=tool, project_id=args.project_id, result=result)


@router.get("/mcp", response_model=Registry)
async def registry(user: Principal = Who):
    return Registry(items=definitions())


@router.post("/mcp/call", response_model=ToolResult)
async def run_tool(body: Call, request: Request, user: Principal = Who):
    return await invoke(request, user, body.tool, body)


@router.post("/mcp", response_model=None)
async def json_rpc(body: Message, request: Request, user: Principal = Who):
    reply = {"jsonrpc": "2.0", "id": body.id}
    if body.id is None:
        if body.method == "notifications/initialized":
            return Response(status_code=202)
        raise ApiError(422, "MCP_ID_REQUIRED", "此 MCP 调用需要请求编号")
    if body.method == "initialize":
        reply["result"] = {"protocolVersion": MCP_VERSION, "capabilities": {"tools": {}},
                           "serverInfo": {"name": "DeskBox", "version": "1.0.0-rc.1"}}
    elif body.method == "ping":
        reply["result"] = {}
    elif body.method == "tools/list":
        reply["result"] = {"tools": [tool.model_dump() for tool in definitions()]}
    elif body.method == "tools/call":
        try:
            args = Arguments.model_validate(body.params.get("arguments", {}))
            name = body.params.get("name")
            if not isinstance(name, str) or name not in TOOLS:
                raise ValueError("无此工具")
            executed = await invoke(request, user, name, args)
            reply["result"] = {"content": [{"type": "text", "text": executed.model_dump_json()}], "isError": False}
        except (ValueError, ValidationError):
            reply["error"] = {"code": -32602, "message": "工具、工程范围或人工确认参数无效"}
        except ApiError as error:
            reply["result"] = {"content": [{"type": "text", "text": error.code + " " + error.message}], "isError": True}
    else:
        reply["error"] = {"code": -32601, "message": "此 MCP 方法未登记"}
    return reply

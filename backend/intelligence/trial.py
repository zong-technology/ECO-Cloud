"""一次受限联调。服务器掌握凭据和已复核的硬上限，后台只能收紧授权。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from backend.auth import Principal, admin
from backend.common import ApiError, now

from .outbound import ProviderTransport

BASE = "https://api.ccmax.lol/v1"
MODELS = ("deepseek-v4.1-flash", "glm-5.3-flash")
PREFIX = "trial."
PROMPT = "Reply OK."
OUTPUT = 256
MAX_REQUESTS = 10
MAX_INPUT = 10_000
MAX_OUTPUT = 3_000
MAX_MONEY = 1_000_000  # micro-CNY
TIMEOUT = 20
router = APIRouter(prefix="/api/v1/models/trial", tags=["限额联调"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Ceiling(Strict):
    # Upper bounds for this exact message, including chat template and all fees.
    input_bound: int = Field(ge=1, le=MAX_INPUT)
    ordinary_micro_cny: int = Field(gt=0, le=MAX_MONEY)
    stream_micro_cny: int = Field(gt=0, le=MAX_MONEY)


class Approval(Strict):
    """Out-of-band operator attestation, never accepted over the API."""

    origin: Literal["https://api.ccmax.lol/v1"]
    evidence_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    key_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    expires: int
    dedicated_no_credit_no_recharge: Literal[True]
    metered_usage_including_reasoning: Literal[True]
    enforced_output_limit: Literal[True]
    hard_remaining_micro_cny: int = Field(gt=0, le=MAX_MONEY)
    list_micro_cny: int = Field(ge=0, le=MAX_MONEY)
    ceilings: dict[str, Ceiling]


class Settings(Strict):
    revision: int = Field(ge=0)
    whitelist: list[str] = Field(min_length=1, max_length=2)
    budget_micro_cny: int = Field(ge=0, le=MAX_MONEY)


class Entry(BaseModel):
    id: str
    at: str
    actor: str
    model: str
    kind: str
    status: str
    reserved_micro_cny: int
    input_bound: int
    output_bound: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    http_status: int | None = None
    first_ms: int | None = None
    elapsed_ms: int | None = None


class State(BaseModel):
    base_url: str = BASE
    supported: list[str] = list(MODELS)
    whitelist: list[str] = list(MODELS)
    revision: int = 0
    budget_micro_cny: int = MAX_MONEY
    approved_micro_cny: int | None = None
    prompt: str = PROMPT
    status: str = "disabled"
    reason: str = ""
    discovered: list[str] = []
    refreshed_at: str | None = None
    attempts: list[Entry] = []
    max_requests: int = MAX_REQUESTS
    max_input: int = MAX_INPUT
    max_output: int = MAX_OUTPUT
    max_per_call: int = OUTPUT
    reserved_micro_cny: int = 0
    input_reserved: int = 0
    output_reserved: int = 0


def approval(key: str) -> tuple[Approval | None, str]:
    if not key or not re.fullmatch(r"[!-~]{8,4096}", key):
        return None, "缺少有效的服务端临时凭据"
    try:
        path = Path(os.environ["ECO_TRIAL_APPROVAL_FILE"])
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as f:
            info = os.fstat(f.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
            ):
                raise ValueError
            raw = f.read(16385)
        if len(raw) > 16384:
            raise ValueError
        p = Approval.model_validate_json(raw)
        evidence = path.with_name(path.name + ".evidence")
        with os.fdopen(
            os.open(evidence, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as proof:
            meta = os.fstat(proof.fileno())
            if (
                not stat.S_ISREG(meta.st_mode)
                or meta.st_uid != os.geteuid()
                or meta.st_mode & 0o077
                or not 0 < meta.st_size <= 8 * 1024 * 1024
                or hashlib.file_digest(proof, "sha256").hexdigest() != p.evidence_sha256
            ):
                raise ValueError
        if (
            p.key_sha256 != hashlib.sha256(key.encode()).hexdigest()
            or p.expires <= time.time()
            or set(p.ceilings) != set(MODELS)
        ):
            raise ValueError
        return p, ""
    except (ValueError, KeyError, OSError):
        return None, "缺少有效的供应商硬限额、计费及用量核验记录"


def fail(status, code, message):
    raise ApiError(status, code, message)


class Trial:
    def __init__(self, directory: Path):
        self.db = directory / "trial.sqlite3"
        self.key = SecretStr(os.environ.pop("ECO_TEST_API_KEY", ""))
        self.running = None
        self.denied = ""
        # A missing approval is never replaced by settings submitted by a browser.
        if self.key.get_secret_value():
            policy, self.denied = approval(self.key.get_secret_value())
            if policy is None:
                self.clear()
        with self.write() as s:
            if s["status"] in ("revoked", "halted", "complete"):
                self.clear()
            if any(x["status"] == "pending" for x in s["attempts"]):
                for x in s["attempts"]:
                    if x["status"] == "pending":
                        x["status"] = "INTERRUPTED_UNKNOWN"
                s.update(status="halted", reason="上次调用中断，用量不明，已锁定")
                self.clear()
        self.db.chmod(0o600)

    @contextmanager
    def write(self):
        db = sqlite3.connect(self.db, timeout=3)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS trial(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)"
            )
            row = db.execute("SELECT payload FROM trial WHERE id=1").fetchone()
            s = json.loads(row[0]) if row else State().model_dump()
            yield s
            payload = json.dumps(s)
            if not row or payload != row[0]:
                db.execute("INSERT OR REPLACE INTO trial VALUES(1,?)", (payload,))
            db.commit()
        finally:
            db.close()

    def clear(self):
        self.key = SecretStr("")
        os.environ.pop("ECO_TEST_API_KEY", None)

    def policy(self, s):
        p, why = approval(self.key.get_secret_value())
        if not p:
            return None, self.denied or why
        if s.get("binding") not in (
            None,
            hashlib.sha256(p.model_dump_json().encode()).hexdigest(),
        ):
            return None, "核验记录已变更，请停止本轮并核账"
        return p, ""

    def view(self):
        with self.write() as s:
            p, reason = self.policy(s)
            result = State.model_validate(s)
            if p:
                result.approved_micro_cny = p.hard_remaining_micro_cny
            if not p and result.status in ("disabled", "active"):
                result.reason = reason
                result.status = "blocked"
            return result

    def public(self):
        state = self.view()
        if state.status != "active":
            return []
        return [
            dict(
                id=PREFIX + m,
                model=m,
                provider="CCMAX · 限额联调",
                enabled=True,
                mode="external",
                capabilities=["text", "streaming"],
            )
            for m in state.whitelist
            if m in state.discovered
        ]

    def configure(self, settings):
        with self.write() as s:
            if s["status"] in ("revoked", "halted", "complete") or any(
                a["status"] == "pending" for a in s["attempts"]
            ):
                fail(409, "TRIAL_LOCKED", "本轮已锁定或有请求尚未结束")
            if settings.revision != s["revision"]:
                fail(409, "TRIAL_STALE", "配置已改变，请刷新")
            if not set(settings.whitelist) <= set(MODELS) or len(
                set(settings.whitelist)
            ) != len(settings.whitelist):
                fail(422, "TRIAL_WHITELIST", "只能选择本轮批准的模型，不允许重复")
            if (
                s["status"] == "active"
                and settings.budget_micro_cny <= s["reserved_micro_cny"]
            ):
                fail(409, "TRIAL_BUDGET", "预算不可低于或等于已用额度，请使用停用按钮")
            if settings.budget_micro_cny < s["reserved_micro_cny"] or (
                s["attempts"] and settings.budget_micro_cny > s["budget_micro_cny"]
            ):
                fail(409, "TRIAL_BUDGET", "已有预留不可退回，开始后不可增加预算")
            s.update(settings.model_dump(), revision=s["revision"] + 1)
        return self.view()

    def action(self, action):
        with self.write() as s:
            if action == "enable":
                if s["status"] != "disabled":
                    fail(409, "TRIAL_LOCKED", "当前状态不能启用")
                p, why = self.policy(s)
                if not p:
                    fail(403, "TRIAL_BLOCKED", why)
                if (
                    not s["budget_micro_cny"]
                    or s["budget_micro_cny"] > p.hard_remaining_micro_cny
                ):
                    fail(403, "TRIAL_LIMIT", "预算须大于零且不高于供应商硬限额")
                s.update(
                    status="active",
                    reason="",
                    binding=hashlib.sha256(p.model_dump_json().encode()).hexdigest(),
                )
            else:
                if action == "revoke":
                    s.update(
                        status="revoked", reason="本轮已撤销，请另行在供应商处吊销令牌"
                    )
                elif s["status"] == "active":
                    s.update(status="disabled", reason="已停用")
                self.clear()
                if self.running:
                    self.running.cancel()
            s["revision"] += 1
        return self.view()

    def reserve(self, actor, model, kind):
        with self.write() as s:
            if s["status"] != "active":
                fail(403, "TRIAL_DISABLED", "受限联调未启用或已停止")
            p, why = self.policy(s)
            if not p:
                self.clear()
                fail(403, "TRIAL_BLOCKED", why)
            calls = s["attempts"]
            if self.running or any(x["status"] == "pending" for x in calls):
                fail(409, "TRIAL_BUSY", "已有请求在执行，不排队、不重试")
            if kind == "list":
                if time.time() - s.get("last_refresh", 0) < 30:
                    fail(429, "TRIAL_COOLDOWN", "刷新间隔至少 30 秒")
                s["last_refresh"] = time.time()
                cost, inp, out = p.list_micro_cny, 0, 0
            else:
                if model not in MODELS or model not in s["whitelist"]:
                    fail(403, "TRIAL_WHITELIST", "模型未获本轮授权")
                if model not in s["discovered"]:
                    fail(409, "TRIAL_NOT_LISTED", "上次成功获取的列表中没有该模型")
                if any(x["kind"] == kind and x["model"] == model for x in calls):
                    fail(409, "TRIAL_DUPLICATE", "该模型的此种调用已经计数")
                plan = p.ceilings[model]
                cost = (
                    plan.stream_micro_cny
                    if kind == "stream"
                    else plan.ordinary_micro_cny
                )
                inp, out = plan.input_bound, OUTPUT
            if (
                len(calls) >= MAX_REQUESTS
                or s["reserved_micro_cny"] >= s["budget_micro_cny"]
                or s["reserved_micro_cny"] + cost
                > min(p.hard_remaining_micro_cny, s["budget_micro_cny"], MAX_MONEY)
                or s["input_reserved"] + inp > MAX_INPUT
                or s["output_reserved"] + out > MAX_OUTPUT
            ):
                fail(429, "TRIAL_LIMIT", "剩余请求、费用或 Token 额度不足，未外发")
            item = Entry(
                id=uuid4().hex,
                actor=actor,
                at=now(),
                model=model,
                kind=kind,
                status="pending",
                input_bound=inp,
                output_bound=out,
                reserved_micro_cny=cost,
            )
            calls.append(item.model_dump())
            s["reserved_micro_cny"] += cost
            s["input_reserved"] += inp
            s["output_reserved"] += out
            s["revision"] += 1
        return item

    def finish(self, item, found):
        with self.write() as s:
            assert s["attempts"][-1]["id"] == item.id
            s["attempts"][-1] = item.model_dump()
            s["revision"] += 1
            if s["status"] == "revoked":
                return
            if item.status != "ok":
                s.update(
                    status="halted", reason="外部调用未可靠结算，已停止并保留全部预留"
                )
                self.clear()
                return
            if found is not None:
                s.update(discovered=found, refreshed_at=now())
            completed = {(x["model"], x["kind"]) for x in s["attempts"]}
            if (
                len(s["attempts"]) >= MAX_REQUESTS
                or s["input_reserved"] >= MAX_INPUT
                or s["output_reserved"] >= MAX_OUTPUT
                or s["reserved_micro_cny"] >= s["budget_micro_cny"]
                or all(
                    (m, k) in completed for m in MODELS for k in ("ordinary", "stream")
                )
            ):
                s.update(status="complete", reason="已达上限或完成四项测试，凭据已释放")
                self.clear()

    async def execute(self, actor, model, kind, emit=None):
        item = self.reserve(actor, model, kind)
        self.running = asyncio.current_task()
        started = time.monotonic()
        found = None
        item.status = "interrupted"
        try:
            async with asyncio.timeout(TIMEOUT):
                result = await exchange(
                    self.key.get_secret_value(), item, started, emit
                )
            if kind == "list":
                found = result
            item.status = "ok"
            return result
        except asyncio.CancelledError:
            if not self.key.get_secret_value():
                item.status = "TRIAL_STOPPED"
                fail(409, item.status, "已终止本轮调用，已发请求须核账")
            raise
        except (TimeoutError, httpx.TimeoutException):
            item.status = "TRIAL_TIMEOUT"
            fail(504, item.status, "供应商请求超时，未重试")
        except ApiError as exc:
            item.status = exc.code
            raise
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            RecursionError,
        ):
            item.status = "TRIAL_INVALID"
            fail(502, item.status, "连接或响应无效，停止本轮并核对账单")
        finally:
            self.running = None
            item.elapsed_ms = round((time.monotonic() - started) * 1000)
            self.finish(item, found)


def transport():
    return ProviderTransport(retries=0, trust_env=False, verify=True)


async def frames(response, stream):
    size = 0
    buffer = b""
    done = False
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > 262144:
            raise ValueError
        if done:
            if chunk.strip(b" \t\r\n"):
                raise ValueError
            continue
        buffer += chunk
        if not stream:
            continue
        while b"\n" in buffer:
            raw, buffer = buffer.split(b"\n", 1)
            line = raw.strip(b" \t\r")
            if not line or line.startswith(b":"):
                continue
            if not line.startswith(b"data:"):
                raise ValueError
            value = line[5:].strip(b" \t")
            if value == b"[DONE]":
                if buffer.strip(b" \t\r\n"):
                    raise ValueError
                done = True
                break
            yield json.loads(value)
    if not stream:
        yield json.loads(buffer)
    elif not done and not re.fullmatch(rb"data:[ \t]*\[DONE\][ \t]*\r?", buffer):
        # EOF can terminate the marker line, but never replace the marker.
        raise ValueError


def _usage_placeholder(choice):
    """Some usage trailers repeat choice 0. Only an inert delta is safe."""
    if choice.keys() - {"index", "delta", "finish_reason", "logprobs"}:
        return False
    if choice.get("logprobs") is not None or "delta" not in choice:
        return False
    delta = choice["delta"]
    if not isinstance(delta, dict):
        return False
    for name, value in delta.items():
        if name == "role" and value in (None, "", "assistant"):
            continue
        if name in ("content", "reasoning_content") and value in (None, ""):
            continue
        if name in ("refusal", "tool_calls", "function_call") and value is None:
            continue
        return False
    return True


def _record_usage(item, usage):
    if not isinstance(usage, dict) or any(
        k in usage for k in ("cost", "charge", "price", "billing", "bill", "fee")
    ):
        raise ValueError
    a, b, total = [
        usage.get(f) for f in ("prompt_tokens", "completion_tokens", "total_tokens")
    ]
    if (
        any(type(n) is not int or n <= 0 for n in (a, b, total))
        or total != a + b
        or a > item.input_bound
        or b > item.output_bound
    ):
        fail(502, "TRIAL_USAGE", "用量异常，已停止")
    details = usage.get("completion_tokens_details")
    if details is not None and not isinstance(details, dict):
        raise ValueError
    reasoning_tokens = (details or {}).get("reasoning_tokens", 0)
    if type(reasoning_tokens) is not int or not 0 <= reasoning_tokens <= b:
        fail(502, "TRIAL_USAGE", "推理用量异常，已停止")
    item.input_tokens, item.output_tokens = a, b


def _echo_prefix(raw: str) -> str:
    """Only the fixed trial prompt has an expected answer. Never filter normal chat."""
    # An unfinished stream may have only padding or O. Allow punctuation only
    # directly after OK, including when it arrives in a separate delta.
    match = re.fullmatch(r"[ \t\r\n]{0,16}(?:(O)|(OK)[.。]?[ \t\r\n]{0,16})?", raw)
    if not match:
        fail(502, "TRIAL_CONTENT", "合成指令未返回预期 OK，已停止")
    return match[1] or match[2] or ""


async def exchange(key, item, started, emit):
    listing = item.kind == "list"
    streaming = item.kind == "stream"
    path = "/models" if listing else "/chat/completions"
    kwargs = {}
    if not listing:
        payload = {
            "model": item.model,
            "messages": [{"role": "user", "content": PROMPT}],
            "stream": streaming,
            "max_tokens": OUTPUT,
            "n": 1,
        }
        if streaming:
            payload["stream_options"] = {"include_usage": True}
        kwargs["json"] = payload
    async with httpx.AsyncClient(
        transport=transport(),
        trust_env=False,
        follow_redirects=False,
        timeout=TIMEOUT,
        headers={"Authorization": "Bearer " + key, "Accept-Encoding": "identity"},
    ) as client:
        async with client.stream(
            "GET" if listing else "POST", BASE + path, **kwargs
        ) as response:
            item.http_status = response.status_code
            if response.status_code != 200:
                fail(
                    502,
                    "TRIAL_HTTP",
                    f"供应商返回 HTTP {response.status_code}，未重试或跟随跳转",
                )
            if any(
                re.search(r"(^|-)(cost|charge|billing|price|fee)(-|$)", name.lower())
                for name in response.headers
            ):
                fail(502, "TRIAL_UNCERTAIN", "上游返回额外计费信息，请核账")
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError
            media = (
                response.headers.get("content-type", "").split(";")[0].strip().lower()
            )
            if media != ("text/event-stream" if streaming else "application/json"):
                raise ValueError
            raw_answer = answer = ""
            finished = False
            metered = False
            async for obj in frames(response, streaming):
                if (
                    not isinstance(obj, dict)
                    or "error" in obj
                    or any(
                        k in obj
                        for k in ("cost", "bill", "price", "billing", "charge", "fee")
                    )
                ):
                    fail(502, "TRIAL_UNCERTAIN", "响应有错误或未知计费字段，须先核账")
                if listing:
                    if "usage" in obj or obj.get("has_more"):
                        fail(
                            502,
                            "TRIAL_LIST",
                            "列表存在未知用量或分页，停止且不自动翻页",
                        )
                    data = obj["data"]
                    if not isinstance(data, list) or len(data) > 2048:
                        raise ValueError
                    ids = [m["id"] for m in data]
                    if any(
                        not isinstance(m, str)
                        or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", m)
                        or key in m
                        for m in ids
                    ):
                        raise ValueError
                    return sorted(set(ids))
                if obj.get("model") != item.model or metered:
                    raise ValueError
                choices = obj["choices"]
                if not isinstance(choices, list) or len(choices) > 1:
                    raise ValueError
                usage = obj.get("usage")
                chunk = ""
                if choices:
                    choice = choices[0]
                    if not isinstance(choice, dict):
                        raise ValueError
                    index = choice.get("index", 0)
                    reason = choice.get("finish_reason")
                    if type(index) is not int or index != 0 or reason not in (None, "stop"):
                        raise ValueError
                    if finished:
                        if not streaming or usage is None or not _usage_placeholder(choice):
                            raise ValueError
                    else:
                        msg = choice["delta" if streaming else "message"]
                        if not isinstance(msg, dict) or msg.get("role") not in (None, "assistant"):
                            raise ValueError
                        if any(msg.get(k) is not None for k in ("tool_calls", "function_call", "refusal")):
                            raise ValueError
                        content = msg.get("content")
                        if content is not None and not isinstance(content, str):
                            raise ValueError
                        chunk = content or ""
                        finished = reason == "stop"
                if usage is not None:
                    if not finished:
                        raise ValueError
                    _record_usage(item, usage)
                    metered = True
                if chunk:
                    raw_answer += chunk
                    canonical = _echo_prefix(raw_answer)
                    chunk = canonical[len(answer):]
                    answer = canonical
                if chunk:
                    if item.first_ms is None:
                        item.first_ms = round((time.monotonic() - started) * 1000)
                    if streaming:
                        await emit({
                            "type": "delta",
                            "text": chunk,
                            "mode": "external",
                            "model": PREFIX + item.model,
                        })
            if not metered or not finished:
                fail(502, "TRIAL_USAGE", "缺少可核实的完整回复与用量，已停止")
            if answer != "OK":
                fail(502, "TRIAL_CONTENT", "合成指令未返回预期 OK，已停止")
            return answer


async def trial_chat(conn, user, body, emit, history, probe):
    model = body.model[len(PREFIX) :]
    if (
        user.kind != "user"
        or user.role != "admin"
        or body.authorized_models != [body.model]
    ):
        fail(403, "TRIAL_CONSENT", "仅允许管理员逐次授权单个模型")
    if (
        probe
        or body.text != PROMPT
        or history
        or body.reasoning
        or body.propose_task
        or body.share_memory
        or body.fallback_models
        or conn.url.path not in ("/api/v1/eco/chat", "/ws/v1/chat")
    ):
        fail(422, "TRIAL_INPUT", "仅接受固定合成文本，禁止记忆、历史、工具或回退")
    kind = "stream" if conn.scope["type"] == "websocket" else "ordinary"
    text = await conn.app.state.trial.execute(user.id, model, kind, emit)
    return dict(
        text=text,
        model=body.model,
        mode="external",
        memory_status="disabled",
        request_id=conn.state.request_id,
    )


@router.get("", response_model=State)
def read(request: Request, user: Principal = Depends(admin)):
    return request.app.state.trial.view()


@router.put("", response_model=State)
def change(settings: Settings, request: Request, user: Principal = Depends(admin)):
    return request.app.state.trial.configure(settings)


@router.post("/{action}", response_model=State)
async def command(
    action: Literal["enable", "disable", "revoke", "refresh"],
    request: Request,
    user: Principal = Depends(admin),
):
    trial = request.app.state.trial
    if action == "refresh":
        await trial.execute(user.id, "", "list")
        return trial.view()
    return trial.action(action)

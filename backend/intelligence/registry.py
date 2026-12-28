"""模型目录由部署者配置。调用方只能选择登记的模型，不能提交上游地址。"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import PrivateAttr, SecretStr, BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.clock import utc_now
from backend.common import ApiError
from .contracts import Level

Capability = Literal["text", "reasoning", "vision", "audio_input", "audio_output",
                     "embedding", "function_calling", "streaming", "structured_output"]
ModelId = str
TEST_ID = "local-test"


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    _secret: SecretStr | None = PrivateAttr(default=None)
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
    provider: str = Field(min_length=1, max_length=80)
    adapter: Literal["deepseek", "openai", "test"]
    model: str = Field(min_length=1, max_length=120)
    capabilities: set[Capability]
    enabled: bool = True
    base_url: str = ""
    key_env: str = Field(default="", pattern=r"^(|[A-Z][A-Z0-9_]{0,63})$")
    timeout: float = Field(default=30, gt=0, le=120)
    max_output: int = Field(default=512, ge=16, le=4096)
    context_bytes: int = Field(default=8192, ge=2048, le=32000)
    input_usd_per_million: Decimal = Field(default=Decimal("0"), ge=0, le=1000)
    output_usd_per_million: Decimal = Field(default=Decimal("0"), ge=0, le=1000)
    # Worst-case price of this adapter's bounded media request, in millionths of a USD.
    media_ceiling_micro_usd: int = Field(default=0, ge=0, le=100000000)
    tts_voice: str = Field(default="alloy", min_length=1, max_length=48)
    output_rate: int = Field(default=24000, ge=8000, le=48000)
    rank: int = Field(default=100, ge=0, le=999)
    difficulty_level: Level | None = None

    @model_validator(mode="after")
    def validate_origin(self):
        if self.adapter == "test":
            if self.id != TEST_ID:
                raise ValueError("测试模型使用保留编号")
            return self
        url = urlsplit(self.base_url)
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or re.search(r"[\s\\]", self.base_url)
                or not (url.scheme == "https" or (url.scheme == "http"
                         and url.hostname in {"localhost", "127.0.0.1", "::1"}))):
            raise ValueError("模型服务地址需要 HTTPS 或本机测试地址")
        if self.id == TEST_ID:
            raise ValueError("模型编号已保留")
        if self.adapter == "deepseek" and self.capabilities.intersection({"vision","audio_input","audio_output"}):
            raise ValueError("DeepSeek 文本适配器不接受多模态能力配置")
        if self.capabilities.intersection({"vision","audio_input","audio_output"}) and not self.media_ceiling_micro_usd:
            raise ValueError("外部媒体能力需要显式单次费用上界")
        if self.capabilities.intersection({"text","reasoning"}) and not (self.input_usd_per_million and self.output_usd_per_million):
            raise ValueError("外部文本模型需要有效的输入与输出费率")
        return self

    @property
    def mode(self):
        return "test" if self.adapter == "test" else "external"

    def endpoint_host(self) -> str:
        """Check writes and legacy entries before using credentials, without DNS."""
        try:
            parts = urlsplit(self.base_url)
            url = httpx.URL(self.base_url)
            host = url.raw_host.decode("ascii").removesuffix(".").lower()
            if (parts.username is not None or parts.netloc.endswith(":")
                    or "%" in parts.netloc or "?" in self.base_url or "#" in self.base_url
                    or not host or host.endswith(".") or parts.port == 0):
                raise ValueError
        except (httpx.InvalidURL, ValueError):
            raise ApiError(422, "MODEL_URL", "请核对模型服务地址") from None
        return host

    def key(self):
        if self.adapter == "test":
            return ""
        if self.key_env == "ECO_TEST_API_KEY" or self.endpoint_host() == "api.ccmax.lol":
            raise ApiError(403,"TRIAL_REQUIRED","该接口仅允许使用服务器限额联调入口")
        if self._secret is not None:
            return self._secret.get_secret_value()
        value = os.getenv(self.key_env, "") if self.key_env else ""
        if self.key_env and not value:
            raise ApiError(503, "MODEL_KEY_MISSING", "服务端未配置此模型凭据")
        return value

    def price(self, input_units: int, output_units: int) -> int:
        amount = self.input_usd_per_million * input_units + self.output_usd_per_million * output_units
        return int(amount.to_integral_value(rounding=ROUND_CEILING))

    def public(self):
        return {"id": self.id, "provider": self.provider, "model": self.model,
                "difficulty_level": self.difficulty_level,
                "capabilities": sorted(self.capabilities), "mode": self.mode, "enabled": self.enabled}


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    models: list[Profile] = Field(default_factory=list, max_length=48)
    daily_micro_usd: int = Field(default=0, ge=0)
    monthly_micro_usd: int = Field(default=0, ge=0)

    @field_validator("models")
    @classmethod
    def unique_ids(cls, profiles):
        ids = [item.id for item in profiles]
        if TEST_ID in ids or len(set(ids)) != len(ids):
            raise ValueError("模型编号重复或保留")
        return profiles


TEST = Profile(id=TEST_ID, provider="本机协议测试", model="fixture-v1", adapter="test",
               capabilities={"text","streaming","vision","audio_input","audio_output"},
               output_rate=16000)


class Registry:
    def __init__(self, data_dir: Path, catalog: Catalog | None = None):
        filename = os.getenv("ECO_AI_MODELS_FILE")
        if catalog is None:
            catalog = Catalog.model_validate_json(Path(filename).read_text("utf-8")) if filename else Catalog()
        self.catalog = catalog
        self.profiles = {item.id: item for item in [TEST, *catalog.models]}
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        self.db = Path(data_dir) / "ai-usage.sqlite3"
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS model_settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS model_calls(
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, model TEXT NOT NULL, capability TEXT NOT NULL,
                    started TEXT NOT NULL, status TEXT NOT NULL, reserved INTEGER NOT NULL,
                    charged INTEGER, input_tokens INTEGER, output_tokens INTEGER, cost_kind TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS model_calls_window ON model_calls(started);
                CREATE TABLE IF NOT EXISTS model_routes(
                    receipt TEXT PRIMARY KEY REFERENCES model_calls(id),
                    difficulty INTEGER NOT NULL, model_level INTEGER NOT NULL, reason TEXT NOT NULL
                );
                """)
        self.db.chmod(0o600)

    def connect(self):
        db = sqlite3.connect(self.db, timeout=3, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def default(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM model_settings WHERE name='default'").fetchone()
        if row and row[0] in self.profiles and self.profiles[row[0]].enabled:
            return row[0]
        return TEST_ID

    def set_default(self, model):
        self.choose("text",model,[model])
        with closing(self.connect()) as db:
            db.execute("INSERT INTO model_settings VALUES ('default',?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",(model,))

    def choose(self, cap: str, explicit: str | None, consent: list[str]) -> Profile:
        if explicit is None:
            preferred = self.default() if cap in ("text","reasoning") else None
            matches = [p for p in self.profiles.values()
                       if p.id in consent and cap in p.capabilities and p.enabled]
            if preferred and preferred != TEST_ID and cap in self.profiles[preferred].capabilities:
                explicit = preferred
            elif matches:
                explicit = min(matches,key=lambda p:(p.rank,p.input_usd_per_million,p.id)).id
            else:
                explicit = TEST_ID
        profile = self.profiles.get(explicit)
        if profile is None or not profile.enabled:
            raise ApiError(404,"MODEL_UNAVAILABLE","模型未登记或已禁用")
        if cap not in profile.capabilities:
            raise ApiError(422,"MODEL_CAPABILITY","模型未声明所需能力")
        if profile.mode == "external" and profile.id not in consent:
            raise ApiError(403,"MODEL_CONSENT","本轮需要授权将相应内容发送至所选模型")
        return profile

    def reserve(self, owner, profile, capability, ceiling, *, route=None):
        now = utc_now()
        today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-01")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for window, limit in ((today,self.catalog.daily_micro_usd),(month,self.catalog.monthly_micro_usd)):
                spent = db.execute("SELECT COALESCE(SUM(COALESCE(charged,reserved)),0) FROM model_calls WHERE started>=?",(window,)).fetchone()[0]
                if ceiling and spent + ceiling > limit:
                    raise ApiError(429,"MODEL_BUDGET","模型费用预留超过日或月预算")
            receipt = uuid4().hex
            db.execute("INSERT INTO model_calls VALUES(?,?,?,?,?,'pending',?,NULL,NULL,NULL,'reserved')",
                       (receipt,owner,profile.id,capability,now.isoformat(),ceiling))
            if route is not None:
                db.execute("INSERT INTO model_routes VALUES(?,?,?,?)",
                           (receipt, route.difficulty, route.model_level, route.reason))
        return receipt

    def settle(self, receipt, profile, status, usage=None):
        # Partial stream usage cannot release the reservation of an unfinished call.
        tokens = usage if status == "succeeded" and usage and None not in usage else (None,None)
        known = tokens[0] is not None
        charge = profile.price(*tokens) if known else None
        with closing(self.connect()) as db:
            db.execute("""
                UPDATE model_calls SET status=?, charged=COALESCE(?,reserved), input_tokens=?, output_tokens=?,
                cost_kind=? WHERE id=? AND status='pending'
            """,(status,charge,*tokens,"reported_tokens" if known else "ceiling",receipt))

    def usage(self, owner=None):
        clause, args = (" WHERE owner=?", (owner,)) if owner is not None else ("", ())
        with closing(self.connect()) as db:
            row = db.execute("""SELECT count(*) AS calls, COALESCE(sum(charged),0) AS charged_micro_usd,
                COALESCE(sum(CASE WHEN charged IS NULL THEN reserved ELSE 0 END),0) AS pending_micro_usd,
                COALESCE(sum(input_tokens),0) AS reported_input_tokens, COALESCE(sum(output_tokens),0) AS reported_output_tokens,
                COALESCE(sum(CASE WHEN cost_kind='ceiling' AND reserved>0 THEN 1 ELSE 0 END),0) AS estimated_calls
                FROM model_calls""" + clause,args).fetchone()
        return {**dict(row),"daily_limit_micro_usd":self.catalog.daily_micro_usd,
                "monthly_limit_micro_usd":self.catalog.monthly_micro_usd}

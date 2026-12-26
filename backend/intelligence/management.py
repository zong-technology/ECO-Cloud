"""管理员目录与服务端加密凭据。只有非敏感配置可读回。"""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

from backend.auth import Principal, admin
from backend.common import ApiError, audit, control
from .registry import Catalog, Profile, Registry

router = APIRouter(tags=["服务器模型配置"])
guard = RLock()


class ManagedProfile(Profile):
    @model_validator(mode="after")
    def web_constraints(self):
        u = urlsplit(self.base_url)
        if self.key_env or self.adapter == "test" or u.scheme != "https" or u.port not in (None,443):
            raise ValueError("后台仅允许 HTTPS 443，不能引用宿主环境变量")
        if not self.capabilities.intersection({"text","reasoning","vision","audio_input","audio_output"}):
            raise ValueError("至少选择一个已接入能力")
        return self


class ManagedCatalog(Catalog):
    models: list[ManagedProfile] = Field(default_factory=list, max_length=48)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: ManagedProfile
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=4096)
    expected_revision: int = Field(ge=0)
    daily_micro_usd: int = Field(ge=0, le=10**11)
    monthly_micro_usd: int = Field(ge=0, le=10**11)


class Settings(BaseModel):
    revision: int
    models: list[ManagedProfile]
    daily_micro_usd: int
    monthly_micro_usd: int


class Vault:
    def __init__(self):
        self.path = Path(os.environ["ECO_WEB_MODELS"]) / "catalog.enc"
        self.cipher = Fernet(Path(os.environ["ECO_WEB_MODELS_KEY"]).read_bytes())
        self.revision = 0
        self.keys = {}
        self.web = None
        if self.path.exists():
            import json
            raw = json.loads(self.cipher.decrypt(self.path.read_bytes()))
            self.revision = raw["revision"]
            self.keys = raw["keys"]
            self.web = ManagedCatalog.model_validate(raw["catalog"])

    def save(self, catalog, keys):
        import json
        payload = {"catalog": catalog.model_dump(mode="json"), "keys": keys, "revision": self.revision+1}
        token = self.cipher.encrypt(json.dumps(payload).encode())
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            try:
                f.write(token)
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, self.path)
            finally:
                Path(f.name).unlink(missing_ok=True)


def load_registry(data_dir, vault=None):
    reg = Registry(data_dir)
    if not os.getenv("ECO_WEB_MODELS"):
        return reg
    vault = vault or Vault()
    if vault.web:
        reg.catalog = Catalog(models=[*reg.catalog.models, *vault.web.models],
                              daily_micro_usd=vault.web.daily_micro_usd,
                              monthly_micro_usd=vault.web.monthly_micro_usd)
        for profile in vault.web.models:
            profile._secret = SecretStr(vault.keys[profile.id])
            reg.profiles[profile.id] = profile
    return reg


def registry(connection):
    state = connection.app.state
    with guard:
        if not hasattr(state, "ai_registry"):
            state.ai_registry = load_registry(state.config.data_dir)
        return state.ai_registry


def view(reg, vault):
    return Settings(revision=vault.revision, models=vault.web.models if vault.web else [],
                    daily_micro_usd=reg.catalog.daily_micro_usd,
                    monthly_micro_usd=reg.catalog.monthly_micro_usd)


def open_vault():
    try:
        return Vault()
    except (OSError, ValueError, InvalidToken, KeyError):
        raise ApiError(503,"VAULT_UNAVAILABLE","请检查服务器配置目录及独立模型密钥") from None


@router.get("/api/v1/models/config", response_model=Settings)
def read_settings(request: Request, user: Principal = Depends(admin)):
    with guard:
        vault = open_vault()
        return view(registry(request),vault)


@router.put("/api/v1/models/config", response_model=Settings)
def update_settings(body: Change, request: Request, user: Principal = Depends(admin)):
    entry = body.profile
    if urlsplit(entry.base_url).hostname=="api.ccmax.lol" or entry.id.startswith("trial."):
        raise ApiError(422,"TRIAL_REQUIRED","该来源和编号仅可使用限额联调入口，请勿粘贴临时密钥")
    with guard:
        vault = open_vault()
        if vault.revision != body.expected_revision:
            raise ApiError(409,"CONFIG_CONFLICT","配置已被其他管理员修改，请刷新后重试")
        profiles = {p.id:p for p in vault.web.models} if vault.web else {}
        prior = profiles.get(entry.id)
        if prior and (prior.base_url,prior.provider,prior.adapter) != (entry.base_url,entry.provider,entry.adapter):
            raise ApiError(409,"ORIGIN_LOCKED","更换供应商或地址需要使用新的模型编号并重新授权")
        if body.api_key is not None:
            key = body.api_key.get_secret_value()
            if not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
                raise ApiError(422,"KEY_INVALID","密钥含无效字符")
            vault.keys[entry.id] = key
        if entry.id not in vault.keys:
            raise ApiError(422,"KEY_REQUIRED","首次登记需要填写密钥")
        profiles[entry.id] = entry
        try:
            vault.web = ManagedCatalog(models=list(profiles.values()),daily_micro_usd=body.daily_micro_usd,
                                monthly_micro_usd=body.monthly_micro_usd)
            candidate = load_registry(request.app.state.config.data_dir, vault)
        except ValidationError:
            raise ApiError(409,"CATALOG_CONFLICT","编号与服务器清单重复或超过模型数量限制") from None
        vault.save(vault.web, vault.keys)
        vault.revision += 1
        request.app.state.ai_registry = candidate
        with control(request.app.state.config, write=True) as db:
            audit(db,"model.configure",user.id,entry.id,request.state.request_id)
        return view(candidate,vault)

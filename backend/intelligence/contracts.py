from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]
ModelIds = Annotated[list[Id], Field(max_length=8)]
Level = Annotated[int, Field(strict=True, ge=1, le=5)]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: Id | None = None
    authorized_models: ModelIds = Field(default_factory=list)
    share_memory: StrictBool = False


class Chat(Options):
    text: str = Field(min_length=1, max_length=3600)
    reasoning: bool = False
    propose_task: bool = False
    fallback_models: ModelIds = Field(default_factory=list)
    difficulty: Literal["auto"] | Level | None = None
    max_cost_micro_usd: int | None = Field(default=None, strict=True, ge=0, le=10**11)

    @model_validator(mode="after")
    def routing_mode(self):
        if self.difficulty is not None and (self.model is not None or self.fallback_models):
            raise ValueError("难度路由不能同时指定固定模型或备用列表")
        if self.difficulty is None and self.max_cost_micro_usd is not None:
            raise ValueError("单轮费用上限需要启用难度路由")
        return self


class SpeechStart(Options):
    sample_rate: Literal[16000] = 16000
    channels: Literal[1] = 1
    encoding: Literal["pcm_s16le"] = "pcm_s16le"
    asr_model: Id | None = None
    tts_model: Id | None = None
    share_session: StrictBool = False


class Vision(Options):
    question: str = Field(default="看看这个是什么。", min_length=1, max_length=600)


class TaskProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1,max_length=160)


class RouteInfo(BaseModel):
    difficulty: Level
    model_level: Level
    reason: str
    reserved_micro_usd: int


class ChatResult(BaseModel):
    route: RouteInfo | None = Field(default=None, exclude_if=lambda value: value is None)
    task_proposal: TaskProposal | None = None
    text: str
    mode: str
    model: str
    memory_status: str
    request_id: str


class VisionResult(BaseModel):
    text: str
    mode: str
    model: str
    request_id: str
    width: int
    height: int


class ModelChoice(BaseModel):
    model: Id


class PublicModel(BaseModel):
    id: str
    provider: str
    model: str
    capabilities: list[str]
    mode: str
    enabled: bool
    difficulty_level: Level | None = Field(default=None, exclude_if=lambda value: value is None)


class ModelUsage(BaseModel):
    calls: int
    charged_micro_usd: int
    pending_micro_usd: int
    reported_input_tokens: int
    reported_output_tokens: int
    estimated_calls: int
    daily_limit_micro_usd: int
    monthly_limit_micro_usd: int


class ModelList(BaseModel):
    models: list[PublicModel]
    default_model: str
    usage: ModelUsage

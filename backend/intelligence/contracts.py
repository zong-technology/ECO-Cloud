from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")]
ModelIds = Annotated[list[Id], Field(max_length=8)]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: Id | None = None
    authorized_models: ModelIds = Field(default_factory=list)
    share_memory: bool = False


class Chat(Options):
    text: str = Field(min_length=1, max_length=3600)
    reasoning: bool = False
    propose_task: bool = False
    fallback_models: ModelIds = Field(default_factory=list)


class SpeechStart(Options):
    sample_rate: Literal[16000] = 16000
    channels: Literal[1] = 1
    encoding: Literal["pcm_s16le"] = "pcm_s16le"
    asr_model: Id | None = None
    tts_model: Id | None = None
    share_session: bool = False


class Vision(Options):
    question: str = Field(default="看看这个是什么。", min_length=1, max_length=600)


class TaskProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1,max_length=160)


class ChatResult(BaseModel):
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

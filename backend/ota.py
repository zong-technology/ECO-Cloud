"""只读 OTA 预检。升级包固定来自管理员挂载的独立目录。"""

import hashlib
import os
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .auth import Principal, bearer, lookup
from .common import ApiError, Input, control, now

router = APIRouter(prefix="/api/v1/ota", tags=["固件预检"])
VERSION_PATTERN = r"^[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(-rc\.[0-9]{1,5})?$"


class Firmware(Input):
    version: str = Field(pattern=VERSION_PATTERN)
    board: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    protocol: int
    channel: Literal["candidate", "stable"]
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    size: int = Field(gt=0, le=16 * 1024 * 1024)
    notes: str = Field(max_length=4000)


class Diagnostic(Input):
    board: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    current: str = Field(pattern=VERSION_PATTERN)
    flash_bytes: int = Field(gt=0, le=32 * 1024 * 1024)
    running_bytes: int = Field(gt=0)
    slot_bytes: int = Field(ge=0)
    dual_slot: bool
    rollback_enabled: bool
    power_stable: bool
    allow_candidate: bool = False


class Decision(BaseModel):
    status: Literal["blocked", "review_required"]
    reasons: list[str]
    update: Firmware | None = None


def version_tuple(value):
    base, _, rc = value.partition("-rc.")
    return (*map(int, base.split(".")), int(rc) if rc else 100000)


def inspect_package(root: Path, trusted_key: Path):
    if trusted_key.resolve().is_relative_to(root.resolve()):
        raise ValueError("公钥与包需要独立的信任来源")
    manifest, signature, binary = [
        root / n for n in ("firmware.json", "firmware.sig", "firmware.bin")
    ]
    if any(f.is_symlink() or not f.is_file() for f in (manifest, signature, binary)):
        raise ValueError("缺少固件材料")
    if manifest.stat().st_size > 32768 or signature.stat().st_size != 64:
        raise ValueError("清单超限")
    key = load_pem_public_key(trusted_key.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("需要 Ed25519 公钥")
    raw = manifest.read_bytes()
    key.verify(signature.read_bytes(), raw)
    image = Firmware.model_validate_json(raw)
    if binary.stat().st_size != image.size:
        raise ValueError("固件大小不匹配")
    with binary.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != image.sha256:
            raise ValueError("固件校验失败")
    if (image.channel == "candidate") != ("-rc." in image.version):
        raise ValueError("发布通道不匹配")
    return image


def evaluate(diag: Diagnostic, image: Firmware):
    errors = []
    if diag.board != image.board or image.protocol != 1:
        errors.append("BOARD_OR_PROTOCOL")
    if image.channel == "candidate" and not diag.allow_candidate:
        errors.append("CANDIDATE_DISABLED")
    if version_tuple(image.version) <= version_tuple(diag.current):
        errors.append("NOT_NEWER")
    if not diag.power_stable:
        errors.append("UNSTABLE_POWER")
    if not diag.dual_slot or not diag.rollback_enabled:
        errors.append("NO_ROLLBACK")
    if (
        diag.slot_bytes < image.size
        or diag.slot_bytes + diag.running_bytes > diag.flash_bytes
    ):
        errors.append("PARTITION_SIZE")
    return Decision(
        status="blocked" if errors else "review_required", reasons=errors, update=image
    )


def device(request: Request):
    who = lookup(request.app.state.config, bearer(request.headers))
    if who.kind != "device" or "audio" not in who.scopes:
        raise ApiError(403, "DEVICE_REQUIRED", "需要设备身份")
    request.state.principal = who
    return who


@router.post("/check", response_model=Decision)
def check(diag: Diagnostic, request: Request, who: Principal = Depends(device)):
    with control(request.app.state.config, write=True) as db:
        db.execute(
            "UPDATE devices SET last_seen=?,firmware=? WHERE id=?",
            (now(), diag.current, who.id),
        )
    root, key = os.getenv("ECO_FIRMWARE_DIR"), os.getenv("ECO_FIRMWARE_PUBLIC_KEY")
    if not root or not key:
        return Decision(status="blocked", reasons=["NO_TRUSTED_PACKAGE"])
    try:
        image = inspect_package(Path(root), Path(key))
    except (OSError, ValueError, InvalidSignature, TypeError):
        return Decision(status="blocked", reasons=["INVALID_PACKAGE"])
    return evaluate(diag, image)

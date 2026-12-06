"""写操作确认令牌（HMAC 签名）。

设计取舍：**不建 pending 表**。令牌里自带 `exp` 和 `rid`（request_id），
执行按 `rid` 幂等；重复点击/网络重试拿到的还是同一张工单，不会产生第二次副作用。

令牌绑定 `uid + cid + act + payload`，所以换用户、换会话、改参数都会验签失败。
有效期默认 10 分钟；写操作不重试（D12）。
"""
import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

from app.config import get_settings

ACTION_TICKET = "create_ticket"
ACTION_REFUND = "submit_refund"


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _secret(secret: str | None = None) -> bytes:
    return (secret or get_settings().confirm_token_secret).encode("utf-8")


def sign_action(payload: dict[str, Any], *, ttl: int | None = None, secret: str | None = None) -> str:
    """生成 `payload.signature` 令牌；自动补 `rid` 和 `exp`。"""
    body = dict(payload)
    body.setdefault("rid", uuid.uuid4().hex)
    body["exp"] = int(time.time()) + (ttl or get_settings().confirm_token_ttl)
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(_secret(secret), raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(sig)}"


def verify_action(
    token: str | None,
    *,
    secret: str | None = None,
    allow_expired: bool = False,
) -> dict[str, Any] | None:
    """验签 + 过期检查；失败一律返回 None（fail-closed）。

    `allow_expired=True` 只用于「过期但签名有效」的重新发卡：
    调用方仍需校验 uid/cid/act，不能拿它直接执行。
    """
    if not token or not isinstance(token, str) or "." not in token:
        return None
    raw_b64, sig_b64 = token.split(".", 1)
    try:
        raw = _b64decode(raw_b64)
        sig = _b64decode(sig_b64)
    except (ValueError, TypeError):
        return None
    expected = hmac.new(_secret(secret), raw, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(body, dict):
        return None
    if not allow_expired and int(body.get("exp", 0)) < int(time.time()):
        return None
    return body

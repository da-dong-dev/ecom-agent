"""访客身份解析。

公网 demo 没有登录体系。如果所有访客都用 `demo_user_id`，会话列表和历史
会互相可见，也能互相删除。这里用前端生成的 `X-Visitor-Id` 做浏览器级隔离：

- 有合法访客 ID → `visitor_<sha1 前 12 位>`；
- 没有（curl、老客户端）→ 退回 `demo_user_id`，保持本地调试可用。

注意：这不是认证，只是隔离。真正的登录体系接入后，这里应替换为令牌解析。
"""

import hashlib
import re

from fastapi import Request

from app.config import get_settings

_VISITOR_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def visitor_user_id(raw: str | None) -> str | None:
    # 直接调用路由函数（测试/脚本）时，Header 参数的默认值是 Header 对象，
    # 不是字符串；这里统一兜底成 None。
    value = raw.strip() if isinstance(raw, str) else ""
    if not value or _VISITOR_RE.match(value) is None:
        return None
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]
    return f"visitor_{digest}"


def resolve_user_id(request: Request) -> str:
    """从请求头解析当前用户；拿不到就退回演示身份。"""
    return user_id_from_header(request.headers.get("x-visitor-id"))


def user_id_from_header(raw: str | None) -> str:
    """给 FastAPI 的 Header 参数用：合法访客 ID 优先，否则退回演示身份。"""
    return visitor_user_id(raw) or get_settings().demo_user_id

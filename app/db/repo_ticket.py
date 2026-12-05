"""工单仓储：确认后建单 + request_id 幂等（D11）。

幂等靠 `tickets.request_id` 唯一索引；先查再插。确认动作由会话锁串行化，
同一会话的重复点击不会并发插入；跨会话的同一 rid 在理论上只可能来自伪造，
查到已有工单但与当前会话不符时拒绝。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.errors import NotFound
from app.db.models import Conversation, Ticket
from app.db.session import session_scope


async def create_ticket_idempotent(
    *,
    conversation_id: int,
    user_id: str,
    ticket_type: str,
    description: str,
    order_id: str | None,
    request_id: str,
    session: AsyncSession | None = None,
) -> tuple[Ticket, bool]:
    """创建工单；返回 `(ticket, duplicate)`。

    归属校验用 conversations.user_id（tickets 表没有 user_id 列）。
    会话不存在/不属于当前用户 → NotFound，不泄露资源是否存在。
    """
    async with session_scope(session) as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None or conv.user_id != user_id or conv.deleted_at is not None:
            raise NotFound("conversation not found")

        existing = await s.scalar(
            select(Ticket).where(Ticket.request_id == request_id)
        )
        if existing is not None:
            if existing.conversation_id != conversation_id:
                # 同一 request_id 被另一个会话占用：说明令牌被复用/伪造
                raise ValueError("request_id conflict")
            return existing, True

        ticket = Ticket(
            conversation_id=conversation_id,
            order_id=order_id,
            ticket_type=ticket_type,
            description=description,
            request_id=request_id,
        )
        s.add(ticket)
        await s.flush()  # 拿到自增 id；事务由 session_scope 或调用方管
        return ticket, False

"""退款提交：订单状态更新 + 退款工单，同一事务。

安全边界：

- 令牌由 rules 出口签发，这里只信**服务端签名过的** amount/order/reason；
- 执行前再查一次订单：归属、状态、金额上限，任何一个不对都拒绝；
- `tickets.request_id` 唯一索引兜底幂等：重复确认返回首次结果，不再改订单；
- 订单状态条件更新：并发下只有第一个请求能把状态改成「退款中」。
"""
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.format import yuan_text
from app.db.errors import NotFound
from app.db.models import Conversation, Order, Ticket
from app.db.session import session_scope

# 可以发起退款的状态；待付款/退款中/已关闭由规则层先排除
_REFUNDABLE_STATUSES = ("待发货", "已发货", "已签收")


async def execute_refund(
    *,
    conversation_id: int,
    user_id: str,
    order_id: str,
    amount: int,
    reason_code: str,
    item_count: int,
    request_id: str,
    session: AsyncSession | None = None,
) -> tuple[Ticket | None, bool, str]:
    """执行退款；返回 `(ticket, duplicate, code)`。

    code：
      - ok：首次执行
      - duplicate：同一 request_id 已执行，返回原工单
      - not_found：订单不存在/不属于当前用户
      - wrong_status：订单状态已变化，不能再退
      - amount_mismatch：金额非法或超过订单实付
    """
    async with session_scope(session) as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None or conv.user_id != user_id or conv.deleted_at is not None:
            raise NotFound("conversation not found")

        # 幂等优先：已有同 request_id 的工单，直接返回，不再动订单
        existing = await s.scalar(
            select(Ticket).where(Ticket.request_id == request_id)
        )
        if existing is not None:
            if existing.conversation_id != conversation_id:
                raise ValueError("request_id conflict")
            return existing, True, "duplicate"

        order = await s.get(Order, order_id)
        if order is None or order.user_id != user_id:
            return None, False, "not_found"
        if order.status not in _REFUNDABLE_STATUSES:
            return None, False, "wrong_status"
        if amount <= 0 or amount > order.amount:
            return None, False, "amount_mismatch"

        # 条件更新：只有状态仍可退时才改成退款中，防并发重复
        result = await s.execute(
            update(Order)
            .where(
                Order.id == order_id,
                Order.user_id == user_id,
                Order.status.in_(_REFUNDABLE_STATUSES),
            )
            .values(status="退款中")
        )
        if result.rowcount != 1:
            return None, False, "wrong_status"

        ticket = Ticket(
            conversation_id=conversation_id,
            order_id=order_id,
            ticket_type="退款",
            description=(
                f"退款申请：{reason_code}，金额{yuan_text(amount)}，"
                f"件数{item_count or 1}"
            ),
            request_id=request_id,
        )
        s.add(ticket)
        await s.flush()
        return ticket, False, "ok"

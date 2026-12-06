"""公共 demo 的访客演示订单。

背景：网页会带 `X-Visitor-Id`，后端把每个浏览器映射成 `visitor_<hash>`；
而种子订单都在 `u1` 名下，访客看不到任何订单，退款流程在公网 demo 上
根本走不到。

做法：访客第一次聊天时，按其 user_id 确定性生成两笔订单（待发货 / 已签收），
幂等插入；不碰 u1 的种子数据，也不跨访客共享。
"""
import hashlib
import logging
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, utcnow
from app.db.session import session_scope

logger = logging.getLogger(__name__)


def demo_order_ids(user_id: str) -> tuple[str, str]:
    """按 user_id 生成稳定的 9 位订单号；同一访客每次结果一致。"""
    digest = hashlib.sha1(user_id.encode("utf-8")).hexdigest()
    base = 100_000_000 + int(digest[:12], 16) % 800_000_000
    return str(base), str(base + 1)


async def ensure_demo_orders(
    user_id: str, *, session: AsyncSession | None = None
) -> int:
    """给访客补两笔演示订单；返回本次新建数量（幂等）。"""
    if not user_id.startswith("visitor_"):
        return 0

    first_id, second_id = demo_order_ids(user_id)
    now = utcnow()
    created = 0

    async with session_scope(session) as s:
        for order_id in (first_id, second_id):
            existing = await s.get(Order, order_id)
            if existing is not None:
                if existing.user_id != user_id:
                    logger.warning(
                        "[演示订单] 订单号冲突，跳过: %s 已属于其他用户", order_id
                    )
                continue

            if order_id == first_id:
                # 待发货：可取消，退款流程最容易走通
                order = Order(
                    id=order_id,
                    user_id=user_id,
                    sku_id="ST-20",
                    spec="石墨灰",
                    category="普通",
                    status="待发货",
                    amount=124900,
                    created_at=now - timedelta(days=1),
                    paid_at=now - timedelta(days=1),
                    shipped_at=None,
                    signed_at=None,
                    quantity=2,
                    tracking_no=None,
                )
            else:
                # 已签收：可走退货退款
                order = Order(
                    id=order_id,
                    user_id=user_id,
                    sku_id="ST-60",
                    spec="标准装",
                    category="普通",
                    status="已签收",
                    amount=9900,
                    created_at=now - timedelta(days=5),
                    paid_at=now - timedelta(days=5),
                    shipped_at=now - timedelta(days=4),
                    signed_at=now - timedelta(days=3),
                    quantity=1,
                    tracking_no=f"SF{order_id}",
                )
            s.add(order)
            created += 1

        if created:
            await s.flush()
    return created

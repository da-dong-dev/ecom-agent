"""退款执行：状态更新 + 工单 + 幂等 + 越权/状态/金额拒绝。"""
from datetime import datetime

import pytest

from app.db.errors import NotFound
from app.db.models import Order, Ticket
from app.db.repo_conversation import create_conversation
from app.db.repo_refund import execute_refund
from sqlalchemy import select


async def _seed(session, *, status="已签收", amount=124900, user_id="u1", order_id="1002"):
    session.add(
        Order(
            id=order_id,
            user_id=user_id,
            sku_id="ST-60",
            status=status,
            amount=amount,
            created_at=datetime(2026, 10, 1, 10, 0),
            quantity=2,
        )
    )
    await session.commit()


async def test_refund_updates_order_and_creates_ticket(session):
    await _seed(session)
    cid = await create_conversation("u1", session=session)

    ticket, duplicate, code = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=124900,
        reason_code="no_reason",
        item_count=2,
        request_id="rid-refund-1",
        session=session,
    )

    assert code == "ok" and duplicate is False
    assert ticket is not None and ticket.ticket_type == "退款"
    order = await session.get(Order, "1002")
    assert order.status == "退款中"


async def test_refund_is_idempotent(session):
    await _seed(session)
    cid = await create_conversation("u1", session=session)

    first, dup1, code1 = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=124900,
        reason_code="no_reason",
        item_count=2,
        request_id="rid-refund-2",
        session=session,
    )
    second, dup2, code2 = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=124900,
        reason_code="no_reason",
        item_count=2,
        request_id="rid-refund-2",
        session=session,
    )

    assert code1 == "ok" and dup1 is False
    assert code2 == "duplicate" and dup2 is True
    assert first.id == second.id
    assert len((await session.execute(select(Ticket))).scalars().all()) == 1


@pytest.mark.parametrize("status", ["待付款", "已关闭", "退款中"])
async def test_refund_rejects_wrong_status(session, status):
    await _seed(session, status=status)
    cid = await create_conversation("u1", session=session)

    ticket, _, code = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=124900,
        reason_code="no_reason",
        item_count=1,
        request_id=f"rid-{status}",
        session=session,
    )
    assert ticket is None and code == "wrong_status"


async def test_refund_rejects_amount_over_order(session):
    await _seed(session, amount=10000)
    cid = await create_conversation("u1", session=session)

    ticket, _, code = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=20000,
        reason_code="no_reason",
        item_count=1,
        request_id="rid-over",
        session=session,
    )
    assert ticket is None and code == "amount_mismatch"


async def test_refund_rejects_other_users_order(session):
    await _seed(session, user_id="u2")
    cid = await create_conversation("u1", session=session)

    ticket, _, code = await execute_refund(
        conversation_id=cid,
        user_id="u1",
        order_id="1002",
        amount=10000,
        reason_code="no_reason",
        item_count=1,
        request_id="rid-other",
        session=session,
    )
    assert ticket is None and code == "not_found"


async def test_refund_rejects_other_users_conversation(session):
    cid = await create_conversation("u1", session=session)
    with pytest.raises(NotFound):
        await execute_refund(
            conversation_id=cid,
            user_id="u2",
            order_id="1002",
            amount=10000,
            reason_code="no_reason",
            item_count=1,
            request_id="rid-conv",
            session=session,
        )

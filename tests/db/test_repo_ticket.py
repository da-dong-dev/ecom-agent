"""工单仓储：归属校验 + request_id 幂等。"""
import pytest

from app.db.errors import NotFound
from app.db.repo_conversation import create_conversation
from app.db.repo_ticket import create_ticket_idempotent


async def test_create_and_duplicate(session):
    cid = await create_conversation("u1", session=session)

    first, duplicate1 = await create_ticket_idempotent(
        conversation_id=cid,
        user_id="u1",
        ticket_type="投诉",
        description="等了三天没人管",
        order_id="1002",
        request_id="rid-1",
        session=session,
    )
    second, duplicate2 = await create_ticket_idempotent(
        conversation_id=cid,
        user_id="u1",
        ticket_type="投诉",
        description="等了三天没人管",
        order_id="1002",
        request_id="rid-1",
        session=session,
    )

    assert duplicate1 is False and duplicate2 is True
    assert first.id == second.id


async def test_cross_user_rejected(session):
    cid = await create_conversation("u1", session=session)

    with pytest.raises(NotFound):
        await create_ticket_idempotent(
            conversation_id=cid,
            user_id="u2",
            ticket_type="投诉",
            description="x",
            order_id=None,
            request_id="rid-2",
            session=session,
        )


async def test_missing_conversation_rejected(session):
    with pytest.raises(NotFound):
        await create_ticket_idempotent(
            conversation_id=9999,
            user_id="u1",
            ticket_type="投诉",
            description="x",
            order_id=None,
            request_id="rid-3",
            session=session,
        )


async def test_same_request_id_in_other_conversation_rejected(session):
    cid1 = await create_conversation("u1", session=session)
    cid2 = await create_conversation("u1", session=session)

    await create_ticket_idempotent(
        conversation_id=cid1,
        user_id="u1",
        ticket_type="投诉",
        description="x",
        order_id=None,
        request_id="rid-4",
        session=session,
    )
    with pytest.raises(ValueError):
        await create_ticket_idempotent(
            conversation_id=cid2,
            user_id="u1",
            ticket_type="投诉",
            description="x",
            order_id=None,
            request_id="rid-4",
            session=session,
        )

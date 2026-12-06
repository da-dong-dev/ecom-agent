"""公共 demo：访客演示订单。"""
from sqlalchemy import select

from app.db.models import Order
from app.services.demo_data import demo_order_ids, ensure_demo_orders


async def test_seeds_two_orders_for_visitor(session):
    created = await ensure_demo_orders("visitor_abc", session=session)
    assert created == 2

    orders = (await session.execute(select(Order).where(Order.user_id == "visitor_abc"))).scalars().all()
    assert {o.status for o in orders} == {"待发货", "已签收"}
    assert {o.amount for o in orders} == {124900, 9900}


async def test_is_idempotent(session):
    assert await ensure_demo_orders("visitor_abc", session=session) == 2
    assert await ensure_demo_orders("visitor_abc", session=session) == 0
    assert len((await session.execute(select(Order))).scalars().all()) == 2


async def test_skips_demo_user(session):
    assert await ensure_demo_orders("u1", session=session) == 0


async def test_ids_are_stable_and_distinct():
    first = demo_order_ids("visitor_a")
    again = demo_order_ids("visitor_a")
    other = demo_order_ids("visitor_b")

    assert first == again
    assert first != other
    assert all(len(oid) == 9 and oid.isdigit() for oid in first + other)

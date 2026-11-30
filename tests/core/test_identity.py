"""访客身份解析：同一浏览器稳定、不同浏览器隔离、缺失时退回演示身份。"""
from fastapi import Header

from app.config import get_settings
from app.core.identity import user_id_from_header, visitor_user_id


def test_same_visitor_is_stable() -> None:
    assert visitor_user_id("browser-a-123456") == visitor_user_id("browser-a-123456")


def test_different_visitors_are_isolated() -> None:
    assert visitor_user_id("browser-a-123456") != visitor_user_id("browser-b-123456")


def test_invalid_visitor_falls_back_to_demo() -> None:
    assert visitor_user_id("bad value with space") is None
    assert user_id_from_header(None) == get_settings().demo_user_id


def test_header_object_default_falls_back() -> None:
    """直接调用路由函数时，Header 参数的默认值是 Header 对象而不是 None。"""
    assert user_id_from_header(Header(None)) == get_settings().demo_user_id

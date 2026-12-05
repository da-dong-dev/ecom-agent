"""写操作确认令牌：签名、篡改、过期、绑定字段。"""
import time

from app.core.confirm import sign_action, verify_action


def test_sign_and_verify_roundtrip():
    token = sign_action({"act": "create_ticket", "uid": "u1", "cid": 7}, secret="s")
    payload = verify_action(token, secret="s")

    assert payload is not None
    assert payload["act"] == "create_ticket"
    assert payload["uid"] == "u1"
    assert payload["cid"] == 7
    assert payload["rid"]
    assert payload["exp"] > time.time()


def test_wrong_secret_fails():
    token = sign_action({"act": "create_ticket"}, secret="s")
    assert verify_action(token, secret="other") is None


def test_tampered_payload_fails():
    token = sign_action({"uid": "u1"}, secret="s")
    body, sig = token.split(".", 1)
    # 改 payload 但保留签名
    tampered = body[:-1] + ("A" if body[-1] != "A" else "B") + "." + sig
    assert verify_action(tampered, secret="s") is None


def test_expired_fails():
    token = sign_action({"uid": "u1"}, ttl=-1, secret="s")
    assert verify_action(token, secret="s") is None


def test_garbage_fails():
    assert verify_action(None, secret="s") is None
    assert verify_action("", secret="s") is None
    assert verify_action("no-dot", secret="s") is None
    assert verify_action("a.b", secret="s") is None


def test_allow_expired_still_verifies_signature():
    token = sign_action({"uid": "u1"}, ttl=-1, secret="s")
    assert verify_action(token, secret="s") is None
    body = verify_action(token, secret="s", allow_expired=True)
    assert body is not None and body["uid"] == "u1"

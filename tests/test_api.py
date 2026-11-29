import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.replies import ClaudeReplier, RuleBasedReplier, to_claude_messages
from app.security import sign

SECRET = "test-secret"


class RecordingReplier:
    """Fake replier that records the history it was given."""

    def __init__(self):
        self.calls = []

    def reply(self, history, contact_name):
        self.calls.append([dict(m) for m in history])
        return f"Reply #{len(self.calls)} to {contact_name}", "fake"


class FailingReplier:
    def reply(self, history, contact_name):
        raise RuntimeError("AI service down")


@pytest.fixture
def make_client(tmp_path):
    def _make(replier):
        app = create_app(db_path=str(tmp_path / "test.db"), replier=replier, webhook_secret=SECRET)
        return TestClient(app)
    return _make


def post_event(client, event_id, text, contact_id="c-1", name="Ana", secret=SECRET):
    body = json.dumps({
        "event_id": event_id,
        "contact": {"id": contact_id, "name": name},
        "message": {"text": text, "channel": "sms"},
    }).encode()
    return client.post(
        "/webhooks/crm/inbound-message",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sign(secret, body)},
    )


def test_health(make_client):
    assert make_client(RecordingReplier()).get("/health").json()["status"] == "ok"


def test_rejects_bad_signature(make_client):
    client = make_client(RecordingReplier())
    assert post_event(client, "e1", "Hi", secret="wrong").status_code == 401


def test_rejects_missing_signature(make_client):
    client = make_client(RecordingReplier())
    resp = client.post("/webhooks/crm/inbound-message", json={"event_id": "e1"})
    assert resp.status_code == 401


def test_rejects_invalid_payload(make_client):
    client = make_client(RecordingReplier())
    body = b'{"event_id": "e1", "contact": {"id": "c-1"}, "message": {"text": ""}}'
    resp = client.post("/webhooks/crm/inbound-message", content=body,
                       headers={"X-Signature": sign(SECRET, body)})
    assert resp.status_code == 422


def test_replies_and_remembers_conversation(make_client):
    replier = RecordingReplier()
    client = make_client(replier)

    r1 = post_event(client, "e1", "Hi, how much is a consultation?")
    r2 = post_event(client, "e2", "Can I book for Friday?")

    assert r1.status_code == r2.status_code == 200
    assert r2.json() == {"contact_id": "c-1", "reply": "Reply #2 to Ana", "generated_by": "fake", "duplicate": False}
    # Second call saw the full history: customer, assistant, customer.
    assert [m["role"] for m in replier.calls[1]] == ["customer", "assistant", "customer"]

    convo = client.get("/contacts/c-1/conversation").json()["messages"]
    assert [m["text"] for m in convo] == [
        "Hi, how much is a consultation?", "Reply #1 to Ana",
        "Can I book for Friday?", "Reply #2 to Ana",
    ]


def test_contacts_are_kept_separate(make_client):
    replier = RecordingReplier()
    client = make_client(replier)
    post_event(client, "e1", "Hello", contact_id="c-1")
    post_event(client, "e2", "Hello", contact_id="c-2", name="Ben")
    assert len(replier.calls[1]) == 1  # Ben's history doesn't include Ana's messages


def test_duplicate_event_is_not_processed_twice(make_client):
    replier = RecordingReplier()
    client = make_client(replier)
    first = post_event(client, "same-id", "Hello").json()
    second = post_event(client, "same-id", "Hello").json()

    assert len(replier.calls) == 1
    assert second["duplicate"] is True and second["reply"] == first["reply"]
    assert len(client.get("/contacts/c-1/conversation").json()["messages"]) == 2


def test_ai_failure_falls_back_to_handoff_message(make_client):
    client = make_client(FailingReplier())
    resp = post_event(client, "e1", "Hello")
    assert resp.status_code == 200
    assert resp.json()["generated_by"] == "error-handoff"


def test_rule_based_replier_handles_stop():
    text, source = RuleBasedReplier().reply([{"role": "customer", "text": "STOP"}], "Ana")
    assert "won't receive any more messages" in text and source == "rule-based"


def test_to_claude_messages_alternates_and_starts_with_user():
    history = [
        {"role": "assistant", "text": "Special offer this week!"},
        {"role": "customer", "text": "Hi"},
        {"role": "customer", "text": "Are you open Saturday?"},
        {"role": "assistant", "text": "Yes, 9 to 5."},
        {"role": "customer", "text": "Great"},
    ]
    assert to_claude_messages(history) == [
        {"role": "user", "content": "Hi\nAre you open Saturday?"},
        {"role": "assistant", "content": "Yes, 9 to 5."},
        {"role": "user", "content": "Great"},
    ]


def test_claude_replier_sends_history_and_reads_text():
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            stop_reason="end_turn",
            model="claude-opus-5-5",
            content=[SimpleNamespace(type="thinking", thinking=""),
                     SimpleNamespace(type="text", text="Hi Ana! Friday 10am works.")],
        )

    fake_client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=fake_create)))
    replier = ClaudeReplier(model="claude-opus-5-5", client=fake_client)
    text, source = replier.reply([{"role": "customer", "text": "Book Friday?"}], "Ana")

    assert text == "Hi Ana! Friday 10am works." and source == "claude-opus-5-5"
    assert captured["messages"] == [{"role": "user", "content": "Book Friday?"}]
    assert "Ana" in captured["system"]


def test_claude_replier_hands_off_on_refusal():
    fake_client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(stop_reason="refusal", model="x", content=[]))))
    text, source = ClaudeReplier(client=fake_client).reply([{"role": "customer", "text": "?"}], "Ana")
    assert source == "refusal-handoff"

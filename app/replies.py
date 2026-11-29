"""Reply generators.

- ClaudeReplier: asks Claude to write the reply, using the conversation history.
- RuleBasedReplier: a simple offline fallback, so the demo runs without an API key.

Both have the same `reply(history, contact_name) -> (text, source)` method,
so the web app doesn't care which one it is using.
"""

import os
from typing import Protocol

import anthropic

SYSTEM_PROMPT = (
    "You are a friendly front-desk assistant for a clinic. You reply to patient "
    "text messages. Keep replies short (1-3 sentences), warm and professional. "
    "Never give medical advice; offer to book a consultation instead. If the "
    "person asks to stop receiving messages, confirm politely and do not ask questions."
)


class Replier(Protocol):
    def reply(self, history: list[dict], contact_name: str) -> tuple[str, str]: ...


def to_claude_messages(history: list[dict]) -> list[dict]:
    """Convert stored history into the Messages API format.

    Our 'customer' role becomes 'user'. Consecutive messages from the same
    side are merged, because the API expects user/assistant turns to alternate.
    The list must also start with a user turn, so a leading assistant
    message (for example an outbound campaign text) is dropped.
    """
    messages: list[dict] = []
    for item in history:
        role = "user" if item["role"] == "customer" else "assistant"
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + item["text"]
        else:
            messages.append({"role": role, "content": item["text"]})
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


class ClaudeReplier:
    def __init__(self, model: str | None = None, client: anthropic.Anthropic | None = None):
        self.model = model or os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
        self.client = client or anthropic.Anthropic()

    def reply(self, history: list[dict], contact_name: str) -> tuple[str, str]:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=1024,
            system=f"{SYSTEM_PROMPT}\nThe patient's first name is {contact_name}.",
            messages=to_claude_messages(history),
            # Short chat replies don't need deep reasoning; low effort keeps them fast and cheap.
            output_config={"effort": "low"},
            # If the model declines for policy reasons, let the API retry on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            return ("Thanks for your message! A member of our team will get back to you shortly.", "refusal-handoff")
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        return (text or "Thanks for your message! We'll get back to you shortly.", response.model)


class RuleBasedReplier:
    """Keyword rules. Good enough to demo the pipeline offline."""

    def reply(self, history: list[dict], contact_name: str) -> tuple[str, str]:
        last = history[-1]["text"].lower() if history else ""
        earlier = sum(1 for m in history if m["role"] == "customer") - 1
        if "stop" in last.split() or "unsubscribe" in last:
            text = f"Understood, {contact_name}. You won't receive any more messages from us."
        elif any(w in last for w in ("price", "cost", "how much")):
            text = f"Hi {contact_name}! Pricing depends on your consultation. Would you like to book a free one?"
        elif any(w in last for w in ("book", "appointment", "schedule", "yes")):
            text = f"Great, {contact_name}! What day and time work best for you this week?"
        else:
            text = f"Hi {contact_name}, thanks for your message! How can we help you today?"
        if earlier > 0:
            text += f" (I can see our earlier {earlier} message(s), so no need to repeat yourself.)"
        return text, "rule-based"


def default_replier() -> Replier:
    """Use Claude when credentials are configured, otherwise the offline rules."""
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return ClaudeReplier()
    return RuleBasedReplier()

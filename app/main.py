"""CRM -> AI reply webhook service.

Flow for POST /webhooks/crm/inbound-message:
  1. Verify the webhook signature.
  2. Skip duplicates (same event_id delivered twice).
  3. Save the customer's message (conversation memory).
  4. Ask the replier (Claude or offline rules) for a reply, using recent history.
  5. Save and return the reply, for the CRM to send back to the customer.
"""

import logging
import os

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from .db import ConversationStore
from .replies import Replier, default_replier
from .security import is_valid_signature

log = logging.getLogger("romea_demo")


class Contact(BaseModel):
    id: str = Field(min_length=1)
    name: str = "there"


class InboundMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    channel: str = "sms"


class InboundWebhook(BaseModel):
    event_id: str = Field(min_length=1)
    contact: Contact
    message: InboundMessage


class ReplyOut(BaseModel):
    contact_id: str
    reply: str
    generated_by: str
    duplicate: bool = False


def create_app(
    db_path: str | None = None,
    replier: Replier | None = None,
    webhook_secret: str | None = None,
) -> FastAPI:
    app = FastAPI(title="CRM AI Auto-Reply Demo", version="1.0.0")
    store = ConversationStore(db_path or os.getenv("DB_PATH", "conversations.db"))
    replier = replier or default_replier()
    secret = webhook_secret or os.getenv("WEBHOOK_SECRET", "dev-secret-change-me")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "replier": type(replier).__name__}

    @app.post("/webhooks/crm/inbound-message", response_model=ReplyOut)
    async def inbound_message(request: Request) -> ReplyOut:
        body = await request.body()  # raw bytes: the signature is over the exact body
        if not is_valid_signature(secret, body, request.headers.get("X-Signature")):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

        try:
            event = InboundWebhook.model_validate_json(body)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors(include_url=False)) from exc

        previous = store.get_processed_reply(event.event_id)
        if previous is not None:
            log.info("Duplicate event %s ignored", event.event_id)
            return ReplyOut(contact_id=event.contact.id, reply=previous, generated_by="cache", duplicate=True)

        store.add_message(event.contact.id, "customer", event.message.text, event.message.channel)
        history = store.history(event.contact.id)

        try:
            reply_text, source = replier.reply(history, event.contact.name)
        except Exception:  # never leave a customer without an answer because the AI call failed
            log.exception("Reply generation failed for contact %s", event.contact.id)
            reply_text, source = "Thanks for your message! A member of our team will reply shortly.", "error-handoff"

        store.add_message(event.contact.id, "assistant", reply_text, event.message.channel)
        store.mark_processed(event.event_id, event.contact.id, reply_text)
        return ReplyOut(contact_id=event.contact.id, reply=reply_text, generated_by=source)

    @app.get("/contacts/{contact_id}/conversation")
    def conversation(contact_id: str, limit: int = 50) -> dict:
        return {"contact_id": contact_id, "messages": store.history(contact_id, limit=min(limit, 200))}

    return app


app = create_app()

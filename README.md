# CRM AI Auto-Reply: FastAPI Webhook Demo

A small FastAPI service that receives **CRM webhooks** when a customer sends a text message, **remembers the conversation**, and writes a reply with the **Claude API**. The CRM then sends that reply back to the customer.

```
Customer SMS ──► CRM ──(signed webhook)──► FastAPI service ──► Claude API
                                               │   ▲
                                     SQLite conversation memory
                                               │
             CRM ◄────────── JSON reply ◄──────┘
```

## Features
- **Webhook endpoint** (`POST /webhooks/crm/inbound-message`) with **HMAC-SHA256 signature checks**, so fake requests are rejected with 401.
- **Conversation memory:** every message is stored in SQLite, and the AI sees the customer's recent history.
- **Idempotency:** CRMs retry webhooks, so the same `event_id` is never answered twice.
- **Claude integration** (`anthropic` Python SDK). History is converted to alternating user/assistant turns, low effort is used for fast chat replies, and model refusals hand off to a human.
- **Safe failure:** if the AI call fails, the customer still gets a polite "a team member will reply" message.
- **Works offline:** with no API key it uses simple keyword rules, so anyone can run the demo.
- **12 automated tests** (pytest), with no API key or internet needed.

## Run it
```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Optional: real AI replies (otherwise the offline rules are used)
export ANTHROPIC_API_KEY=sk-ant-...  # never commit your key

uvicorn app.main:app --reload
```
Then, in a second terminal:
```bash
python scripts/send_test_webhook.py "Hi, how much is a consultation?"
python scripts/send_test_webhook.py "Can I book Friday?"
curl http://127.0.0.1:8000/contacts/c-42/conversation
```
Interactive API docs: http://127.0.0.1:8000/docs

## Tests
```bash
pytest -q
```

## Example webhook body
```json
{
  "event_id": "8f1c...",
  "contact": {"id": "c-42", "name": "Ana"},
  "message": {"text": "Can I book Friday?", "channel": "sms"}
}
```
Header: `X-Signature: sha256=<HMAC-SHA256 of the raw body using WEBHOOK_SECRET>`

## Project layout
| File | What it does |
|---|---|
| `app/main.py` | FastAPI app and routes: signature check, duplicate check, save, reply |
| `app/db.py` | SQLite conversation memory and processed-event log |
| `app/replies.py` | `ClaudeReplier` (Claude API) and `RuleBasedReplier` (offline) |
| `app/security.py` | HMAC webhook signing and verification |
| `scripts/send_test_webhook.py` | Acts as the CRM: sends a signed webhook |
| `tests/test_api.py` | Tests for signatures, memory, duplicates, failures and the Claude request format |

## Configuration (environment variables)
| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | (none) | Turns on Claude replies |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Which Claude model to use |
| `WEBHOOK_SECRET` | `dev-secret-change-me` | Shared secret with the CRM |
| `DB_PATH` | `conversations.db` | SQLite file |

## Next steps (production)
- Respond to the CRM straight away and generate the reply in a background job (queue), so slow AI calls never time out the webhook.
- Move from SQLite to PostgreSQL, add authentication to the `/contacts` endpoint, and add structured logging and monitoring.

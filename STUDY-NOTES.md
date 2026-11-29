# Study Notes: be ready to explain every line

Romea.AI will ask about this project in the video call, so make sure you understand it before you show it. Read each file in this order and answer these questions in your own words.

## 1. `app/security.py`: webhook signatures
- **What is a webhook?** An HTTP request that another system (the CRM) sends to *your* server when something happens, for example "a customer replied".
- **Why sign it?** The endpoint is public. HMAC proves the request came from someone who knows the shared secret.
- **Why `hmac.compare_digest`?** A normal `==` can stop at the first different character. That timing difference can leak information, so compare_digest always takes the same time.
- **Why sign the *raw* body?** Re-encoding the JSON could change spacing or key order, and then the signature wouldn't match.

## 2. `app/db.py`: conversation memory
- `messages` stores every message for each contact. `history()` returns the last 20, oldest first.
- `processed_events` is for **idempotency**. CRMs retry a webhook if they don't get a fast 200, so we remember each `event_id` and return the saved reply instead of answering twice.
- Why the lock? FastAPI can run requests on several threads, and a single SQLite connection isn't safe to share without one.

## 3. `app/replies.py`: AI replies
- `to_claude_messages()`: the Messages API needs turns to alternate `user` → `assistant` and start with `user`. Our DB can have two customer texts in a row, so they're merged.
- `ClaudeReplier` calls `client.beta.messages.create(...)` with:
  - `system`: instructions (be short, no medical advice, respect STOP).
  - `messages`: the conversation history, which is the "memory".
  - `output_config={"effort": "low"}`: chat replies don't need deep reasoning, so they're faster and cheaper.
  - `fallbacks="default"` with the `server-side-fallback` beta: if the model declines a request for safety-policy reasons, the API retries it on a fallback model.
  - We check `stop_reason == "refusal"` and hand off to a human.
  - We read only the `text` blocks from `response.content`. Other block types, such as `thinking`, can also appear.
- `RuleBasedReplier` uses keyword rules so the demo works with no API key.
- Both have the same `reply()` method, so either one can be passed into `create_app()`. This is called **dependency injection**, and it's how the tests use a fake replier.

## 4. `app/main.py`: the API
1. Read the raw body, then verify the signature (401 if it fails).
2. Validate the JSON with Pydantic models (422 if it's invalid).
3. Duplicate check, then save the customer message.
4. Load the history and generate a reply. Any error leads to the handoff message, so the customer is never left without an answer.
5. Save the reply, mark the event as processed, and return the JSON.

## 5. `tests/test_api.py`
Run `pytest -q` and read each test name. You should be able to say what each one protects against.

## Likely interview questions
- *"What would you change for production?"* Answer the webhook immediately and process the reply in a background queue. Use PostgreSQL instead of SQLite. Add authentication on `/contacts`. Add logging and monitoring.
- *"How does the AI remember past messages?"* The model itself has no memory. We store the history ourselves and send the recent messages with every request.
- *"What happens if Claude is down?"* We catch the error and send a polite handoff message. A next step would be to retry with backoff, or alert a human.
- *"Why FastAPI?"* It's fast and has type hints with Pydantic validation. It also generates automatic API docs at `/docs`, and it supports async.

## Before you record the Loom video
1. Run `pytest -q` and show 12 passed.
2. Start the server and run the two `send_test_webhook.py` commands, then show the conversation endpoint.
3. Open `/docs` in the browser to show the automatic documentation.
4. Show the code in `replies.py` and explain `to_claude_messages()`, which is the most interesting design detail.

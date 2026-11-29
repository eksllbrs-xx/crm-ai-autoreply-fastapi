"""Send a signed test webhook to the running server, like a CRM would.

Usage:
    python scripts/send_test_webhook.py "Hi, how much is a consultation?"
    python scripts/send_test_webhook.py "Can I book Friday?" --contact c-42 --name Ana
"""

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.security import sign  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("text")
    parser.add_argument("--contact", default="c-42")
    parser.add_argument("--name", default="Ana")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    body = json.dumps({
        "event_id": str(uuid.uuid4()),
        "contact": {"id": args.contact, "name": args.name},
        "message": {"text": args.text, "channel": "sms"},
    }).encode()
    secret = os.getenv("WEBHOOK_SECRET", "dev-secret-change-me")
    resp = httpx.post(
        f"{args.url}/webhooks/crm/inbound-message",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sign(secret, body)},
        timeout=60,
    )
    print(resp.status_code, json.dumps(resp.json(), indent=2))


if __name__ == "__main__":
    main()

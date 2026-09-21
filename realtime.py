from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

CHANNEL_NAME = "frankiebot_events"


async def publish_event(session, event: dict[str, Any]) -> None:
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": CHANNEL_NAME, "payload": payload},
    )

"""Shared aiokafka producer.

Owned by the FastAPI lifespan (main.py). Other modules — agent nodes,
SOAR dispatch — should call ``publish()`` to reuse the same producer
instead of opening their own connections per event.

Publishing is best-effort: if the broker is down the event is logged
and dropped so the voice flow keeps working. Callers that need
delivery confirmation can check the returned bool.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from aiokafka import AIOKafkaProducer

logger = logging.getLogger(__name__)

TOPIC_SOAR_ACTIONS = "soar.actions"
TOPIC_SECURITY_ALERTS = "security.alerts"
TOPIC_VOICE_SESSIONS = "voice.sessions"

_producer: AIOKafkaProducer | None = None


async def start_producer() -> None:
    """Create and start the shared producer. Idempotent."""
    global _producer
    if _producer is not None:
        return
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092")
    producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap,
        value_serializer=lambda v: json.dumps(v, default=str).encode(),
        key_serializer=lambda k: k.encode() if k is not None else None,
        acks="all",
    )
    try:
        await producer.start()
    except Exception:
        await producer.stop()
        raise
    _producer = producer
    logger.info("kafka producer ready at %s", bootstrap)


async def stop_producer() -> None:
    """Flush pending messages and stop the producer. Idempotent."""
    global _producer
    if _producer is None:
        return
    producer, _producer = _producer, None
    await producer.stop()
    logger.info("kafka producer stopped")


async def publish(topic: str, event: dict[str, Any], key: str | None = None) -> bool:
    """Publish one JSON event; returns False (and logs) on any failure.

    ``key`` controls partition assignment — pass a stable id (session id,
    account name) when per-entity ordering matters.
    """
    if _producer is None:
        logger.warning("kafka publish skipped (producer not started): %s", topic)
        return False
    try:
        await _producer.send_and_wait(topic, event, key=key)
        return True
    except Exception:
        logger.exception("kafka publish failed: topic=%s key=%s", topic, key)
        return False

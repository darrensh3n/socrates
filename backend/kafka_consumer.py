"""Async Kafka consumer feeding the live-log WebSocket.

Consumes ``soar.actions``, ``voice.sessions`` and ``security.alerts``
into a small in-memory
buffer (last 100 events per topic, pruned to the last hour) and fans new
events out to subscribed WebSocket clients via per-client queues.

Owned by the FastAPI lifespan (main.py): ``start_consumer()`` on boot,
``stop_consumer()`` on shutdown. Broker loss is non-fatal — the consume
loop logs and retries with backoff, and already-buffered events keep
serving new subscribers.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import deque
from typing import Any

from aiokafka import AIOKafkaConsumer

from kafka_client import (
    TOPIC_SECURITY_ALERTS,
    TOPIC_SOAR_ACTIONS,
    TOPIC_VOICE_SESSIONS,
)

logger = logging.getLogger(__name__)

TOPICS = (TOPIC_SOAR_ACTIONS, TOPIC_VOICE_SESSIONS, TOPIC_SECURITY_ALERTS)

BUFFER_SIZE = 100
BUFFER_MAX_AGE_SECONDS = 3600
RETRY_DELAY_SECONDS = 5
# aiokafka retries dead brokers inside fetch without surfacing an error,
# so an idle iterator is indistinguishable from a lost broker. Probe the
# broker on this interval and rebuild the consumer when it fails.
HEALTH_CHECK_INTERVAL_SECONDS = 15
HEALTH_CHECK_TIMEOUT_SECONDS = 10
# Per-subscriber queue bound: a client this far behind is dropped rather
# than letting its backlog grow without limit.
SUBSCRIBER_QUEUE_SIZE = 500

_buffers: dict[str, deque[tuple[float, dict[str, Any]]]] = {
    topic: deque(maxlen=BUFFER_SIZE) for topic in TOPICS
}
_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
_task: asyncio.Task | None = None
# Next offset to consume per (topic, partition). Survives consumer
# rebuilds after broker loss so events aren't re-buffered twice.
_positions: dict[tuple[str, int], int] = {}


def _deserialize(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {"raw": raw.decode(errors="replace")}
    if not isinstance(value, dict):
        return {"raw": value}
    return value


def subscribe() -> asyncio.Queue[dict[str, Any]]:
    """Register a live-event queue for one WebSocket client."""
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue[dict[str, Any]]) -> None:
    _subscribers.discard(q)


def snapshot() -> list[dict[str, Any]]:
    """Buffered events from all topics, oldest first, last hour only."""
    cutoff = time.time() - BUFFER_MAX_AGE_SECONDS
    entries = [
        (received, entry)
        for buf in _buffers.values()
        for received, entry in buf
        if received >= cutoff
    ]
    entries.sort(key=lambda item: item[0])
    return [entry for _, entry in entries]


def _broadcast(entry: dict[str, Any]) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(entry)
        except asyncio.QueueFull:
            # Client is not draining; drop it. Its WebSocket handler will
            # notice on disconnect and clean up via unsubscribe().
            logger.warning("dropping slow /ws/logs subscriber")
            _subscribers.discard(q)


async def _seek_start(consumer: AIOKafkaConsumer) -> None:
    """Position each partition: resume where we left off, else rewind ~1h
    so the buffer starts pre-populated."""
    fresh = []
    for tp in consumer.assignment():
        pos = _positions.get((tp.topic, tp.partition))
        if pos is not None:
            consumer.seek(tp, pos)
        else:
            fresh.append(tp)
    if not fresh:
        return
    target_ms = int((time.time() - BUFFER_MAX_AGE_SECONDS) * 1000)
    offsets = await consumer.offsets_for_times({tp: target_ms for tp in fresh})
    for tp, offset_time in offsets.items():
        if offset_time is not None:
            consumer.seek(tp, offset_time.offset)
        # None: no messages newer than target — stay at latest
        # (auto_offset_reset) and only stream new events.


async def _consume_forever() -> None:
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092")
    while True:
        consumer = AIOKafkaConsumer(
            *TOPICS,
            bootstrap_servers=bootstrap,
            group_id=None,
            enable_auto_commit=False,
            auto_offset_reset="latest",
            value_deserializer=_deserialize,
        )
        try:
            await consumer.start()
            await _seek_start(consumer)
            logger.info("kafka consumer ready at %s topics=%s", bootstrap, TOPICS)
            last_probe = time.monotonic()
            while True:
                batches = await consumer.getmany(timeout_ms=1000)
                for msgs in batches.values():
                    for msg in msgs:
                        _positions[(msg.topic, msg.partition)] = msg.offset + 1
                        entry = {"topic": msg.topic, "event": msg.value}
                        _buffers[msg.topic].append((time.time(), entry))
                        _broadcast(entry)
                if time.monotonic() - last_probe >= HEALTH_CHECK_INTERVAL_SECONDS:
                    await asyncio.wait_for(
                        consumer.end_offsets(list(consumer.assignment())),
                        timeout=HEALTH_CHECK_TIMEOUT_SECONDS,
                    )
                    last_probe = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "kafka consumer error; retrying in %ss", RETRY_DELAY_SECONDS
            )
        finally:
            try:
                await consumer.stop()
            except Exception:
                logger.exception("kafka consumer stop failed")
        await asyncio.sleep(RETRY_DELAY_SECONDS)


async def start_consumer() -> None:
    """Launch the background consume loop. Idempotent."""
    global _task
    if _task is not None and not _task.done():
        return
    _task = asyncio.create_task(_consume_forever(), name="kafka-log-consumer")


async def stop_consumer() -> None:
    """Cancel the consume loop and wait for shutdown. Idempotent."""
    global _task
    if _task is None:
        return
    task, _task = _task, None
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception("kafka consumer task failed during shutdown")

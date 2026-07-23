import asyncio
from collections import deque
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import kafka_consumer
from kafka_consumer import (
    BUFFER_MAX_AGE_SECONDS,
    BUFFER_SIZE,
    SUBSCRIBER_QUEUE_SIZE,
    TOPIC_SECURITY_ALERTS,
    TOPIC_SOAR_ACTIONS,
    TOPICS,
)


@pytest.fixture(autouse=True)
def reset_state():
    """Consumer keeps buffers/subscribers/task/positions in module globals; clear between tests."""
    kafka_consumer._buffers = {t: deque(maxlen=BUFFER_SIZE) for t in TOPICS}
    kafka_consumer._subscribers = set()
    kafka_consumer._task = None
    kafka_consumer._positions = {}
    yield
    kafka_consumer._task = None


# --- _deserialize -----------------------------------------------------------

def test_deserialize_valid_json_dict():
    assert kafka_consumer._deserialize(b'{"a": 1}') == {"a": 1}


def test_deserialize_non_dict_json_wrapped():
    assert kafka_consumer._deserialize(b"[1, 2, 3]") == {"raw": [1, 2, 3]}


def test_deserialize_invalid_json_wrapped_as_raw():
    assert kafka_consumer._deserialize(b"not json") == {"raw": "not json"}


def test_deserialize_bad_utf8_does_not_raise():
    out = kafka_consumer._deserialize(b"\xff\xfe")
    assert "raw" in out


# --- subscribe / unsubscribe -----------------------------------------------

def test_subscribe_registers_bounded_queue():
    q = kafka_consumer.subscribe()
    assert q in kafka_consumer._subscribers
    assert q.maxsize == SUBSCRIBER_QUEUE_SIZE


def test_unsubscribe_removes_queue():
    q = kafka_consumer.subscribe()
    kafka_consumer.unsubscribe(q)
    assert q not in kafka_consumer._subscribers


def test_unsubscribe_unknown_queue_is_noop():
    kafka_consumer.unsubscribe(asyncio.Queue())  # not registered — must not raise


# --- snapshot ---------------------------------------------------------------

def test_snapshot_returns_events_oldest_first():
    now = 1000.0
    with patch("kafka_consumer.time.time", return_value=now):
        kafka_consumer._buffers[TOPIC_SOAR_ACTIONS].append((now - 10, {"n": "older"}))
        kafka_consumer._buffers[TOPIC_SECURITY_ALERTS].append((now - 1, {"n": "newer"}))
        out = kafka_consumer.snapshot()
    assert out == [{"n": "older"}, {"n": "newer"}]


def test_snapshot_drops_events_older_than_max_age():
    now = 10_000.0
    with patch("kafka_consumer.time.time", return_value=now):
        kafka_consumer._buffers[TOPIC_SOAR_ACTIONS].append(
            (now - BUFFER_MAX_AGE_SECONDS - 1, {"n": "stale"})
        )
        kafka_consumer._buffers[TOPIC_SOAR_ACTIONS].append((now - 5, {"n": "fresh"}))
        out = kafka_consumer.snapshot()
    assert out == [{"n": "fresh"}]


def test_snapshot_empty_when_no_events():
    assert kafka_consumer.snapshot() == []


# --- _broadcast -------------------------------------------------------------

def test_broadcast_delivers_to_all_subscribers():
    q1 = kafka_consumer.subscribe()
    q2 = kafka_consumer.subscribe()
    entry = {"topic": TOPIC_SOAR_ACTIONS, "event": {"x": 1}}
    kafka_consumer._broadcast(entry)
    assert q1.get_nowait() == entry
    assert q2.get_nowait() == entry


def test_broadcast_drops_full_subscriber():
    q = asyncio.Queue(maxsize=1)
    q.put_nowait({"filler": True})  # now full
    kafka_consumer._subscribers.add(q)
    kafka_consumer._broadcast({"topic": TOPIC_SOAR_ACTIONS, "event": {}})
    assert q not in kafka_consumer._subscribers


def test_broadcast_keeps_healthy_subscribers_when_one_dropped():
    full = asyncio.Queue(maxsize=1)
    full.put_nowait({"filler": True})
    healthy = kafka_consumer.subscribe()
    kafka_consumer._subscribers.add(full)
    entry = {"topic": TOPIC_SOAR_ACTIONS, "event": {"x": 1}}
    kafka_consumer._broadcast(entry)
    assert full not in kafka_consumer._subscribers
    assert healthy in kafka_consumer._subscribers
    assert healthy.get_nowait() == entry


# --- start_consumer / stop_consumer ----------------------------------------

async def test_start_consumer_launches_task():
    started = asyncio.Event()

    async def fake_loop():
        started.set()
        await asyncio.sleep(3600)

    with patch("kafka_consumer._consume_forever", fake_loop):
        await kafka_consumer.start_consumer()
        await asyncio.wait_for(started.wait(), timeout=1)
        assert kafka_consumer._task is not None
        await kafka_consumer.stop_consumer()


async def test_start_consumer_is_idempotent():
    async def fake_loop():
        await asyncio.sleep(3600)

    with patch("kafka_consumer._consume_forever", fake_loop):
        await kafka_consumer.start_consumer()
        first = kafka_consumer._task
        await kafka_consumer.start_consumer()
        assert kafka_consumer._task is first
        await kafka_consumer.stop_consumer()


async def test_stop_consumer_cancels_task():
    async def fake_loop():
        await asyncio.sleep(3600)

    with patch("kafka_consumer._consume_forever", fake_loop):
        await kafka_consumer.start_consumer()
        task = kafka_consumer._task
        await kafka_consumer.stop_consumer()
        assert task.cancelled()
        assert kafka_consumer._task is None


async def test_stop_consumer_without_start_is_noop():
    await kafka_consumer.stop_consumer()
    assert kafka_consumer._task is None


# --- _seek_start ------------------------------------------------------------

async def test_seek_start_resumes_from_saved_position():
    tp = MagicMock(topic=TOPIC_SOAR_ACTIONS, partition=0)
    kafka_consumer._positions[(TOPIC_SOAR_ACTIONS, 0)] = 42
    consumer = MagicMock()
    consumer.assignment.return_value = [tp]
    consumer.offsets_for_times = AsyncMock()

    await kafka_consumer._seek_start(consumer)

    consumer.seek.assert_called_once_with(tp, 42)
    consumer.offsets_for_times.assert_not_awaited()  # had a position — no time-lookup needed


async def test_seek_start_rewinds_fresh_partition_by_time():
    tp = MagicMock(topic=TOPIC_SOAR_ACTIONS, partition=0)
    consumer = MagicMock()
    consumer.assignment.return_value = [tp]
    consumer.offsets_for_times = AsyncMock(return_value={tp: MagicMock(offset=7)})

    await kafka_consumer._seek_start(consumer)

    consumer.offsets_for_times.assert_awaited_once()
    consumer.seek.assert_called_once_with(tp, 7)


async def test_seek_start_stays_at_latest_when_no_offset_for_time():
    tp = MagicMock(topic=TOPIC_SOAR_ACTIONS, partition=0)
    consumer = MagicMock()
    consumer.assignment.return_value = [tp]
    consumer.offsets_for_times = AsyncMock(return_value={tp: None})

    await kafka_consumer._seek_start(consumer)

    consumer.seek.assert_not_called()  # None -> fall through to auto_offset_reset

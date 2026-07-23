from unittest.mock import AsyncMock, patch

import pytest

import kafka_client


@pytest.fixture(autouse=True)
def reset_producer():
    """kafka_client keeps its producer in a module global; clear it so tests don't leak state."""
    kafka_client._producer = None
    yield
    kafka_client._producer = None


async def test_publish_without_started_producer_returns_false():
    ok = await kafka_client.publish(kafka_client.TOPIC_SECURITY_ALERTS, {"foo": "bar"})
    assert ok is False


async def test_publish_sends_event_and_returns_true():
    mock_producer = AsyncMock()
    kafka_client._producer = mock_producer

    ok = await kafka_client.publish(kafka_client.TOPIC_SECURITY_ALERTS, {"foo": "bar"}, key="abc")

    assert ok is True
    mock_producer.send_and_wait.assert_awaited_once_with(
        kafka_client.TOPIC_SECURITY_ALERTS, {"foo": "bar"}, key="abc"
    )


async def test_publish_returns_false_on_send_failure():
    mock_producer = AsyncMock()
    mock_producer.send_and_wait.side_effect = RuntimeError("broker unreachable")
    kafka_client._producer = mock_producer

    ok = await kafka_client.publish(kafka_client.TOPIC_SECURITY_ALERTS, {"foo": "bar"})

    assert ok is False


async def test_start_producer_is_idempotent():
    existing = AsyncMock()
    kafka_client._producer = existing

    with patch("kafka_client.AIOKafkaProducer") as mock_cls:
        await kafka_client.start_producer()

    mock_cls.assert_not_called()
    assert kafka_client._producer is existing


async def test_start_producer_creates_and_starts():
    mock_instance = AsyncMock()
    with patch("kafka_client.AIOKafkaProducer", return_value=mock_instance) as mock_cls:
        await kafka_client.start_producer()

    mock_cls.assert_called_once()
    mock_instance.start.assert_awaited_once()
    assert kafka_client._producer is mock_instance


async def test_start_producer_uses_acks_all():
    """acks=all keeps alerts durable across broker failover; guard against silent regression."""
    mock_instance = AsyncMock()
    with patch("kafka_client.AIOKafkaProducer", return_value=mock_instance) as mock_cls:
        await kafka_client.start_producer()

    _, kwargs = mock_cls.call_args
    assert kwargs["acks"] == "all"


async def test_start_producer_stops_and_reraises_on_failure():
    mock_instance = AsyncMock()
    mock_instance.start.side_effect = RuntimeError("connect failed")

    with patch("kafka_client.AIOKafkaProducer", return_value=mock_instance):
        with pytest.raises(RuntimeError, match="connect failed"):
            await kafka_client.start_producer()

    mock_instance.stop.assert_awaited_once()
    assert kafka_client._producer is None


async def test_stop_producer_without_start_is_noop():
    await kafka_client.stop_producer()
    assert kafka_client._producer is None


async def test_stop_producer_flushes_and_clears():
    mock_instance = AsyncMock()
    kafka_client._producer = mock_instance

    await kafka_client.stop_producer()

    mock_instance.stop.assert_awaited_once()
    assert kafka_client._producer is None

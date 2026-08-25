#!/usr/bin/env python3
"""Replay security events from Elasticsearch onto the ``security.alerts`` Kafka topic.

Source-agnostic: reads any index with an ``@timestamp`` field (the synthetic
``synthetic-alerts`` index from generate.py, or the real ``botsv3`` dataset),
walks it in chronological order, and publishes each event paced by its
original inter-event gaps.

Pacing model: pick a dataset start point (``--start`` or the earliest event),
map it to "now", then publish each event when its time-shifted moment arrives,
compressed by ``--speed`` (60 = one dataset-hour per wall-clock minute).
``--max-eps`` caps the publish rate through burst windows so the frontend
event stream stays readable.

Each published alert carries a fresh ``@timestamp`` (replay wall-clock time)
so live dashboards look current; the source event's own time is preserved in
``original_timestamp`` for pivoting back into Elasticsearch.

Usage:
    ELASTIC_USERNAME=elastic ELASTIC_PASSWORD=... \\
      python scripts/replay_alerts.py [--index synthetic-alerts] [--speed 60]
          [--start ISO] [--end ISO] [--max-eps 10] [--limit N] [--dry-run]

Ctrl-C stops cleanly; rerun with --start to resume from any point.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from elasticsearch import Elasticsearch

# Severity/confidence classification lives in one place — backend/alerts.py —
# so a live-replayed alert and one fetched via GET /api/alerts always agree.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from alerts import classify, event_type_label  # noqa: E402

TOPIC = "security.alerts"
ES_URL = os.environ.get("ELASTIC_URL", "http://localhost:9200")
PAGE_SIZE = 500
PIT_KEEP_ALIVE = "2m"
HEARTBEAT_EVERY = 50

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("elastic_transport").setLevel(logging.WARNING)
logger = logging.getLogger("replay")


def parse_iso(text: str) -> datetime:
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def get_field(doc: dict[str, Any], path: str) -> Any:
    """Fetch a field that may be stored flat ("user.name") or nested
    ({"user": {"name": ...}}) — generate.py writes flat keys, the BOTSv3
    ingest writes nested objects."""
    if path in doc:
        return doc[path]
    node: Any = doc
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def build_alert(
    doc: dict[str, Any], doc_id: str, source_index: str, speed: float
) -> dict[str, Any]:
    """Normalize a source document into the alert shape published to Kafka."""
    event = {
        "action": get_field(doc, "event.action"),
        "category": get_field(doc, "event.category"),
        "outcome": get_field(doc, "event.outcome"),
        "dataset": get_field(doc, "event.dataset"),
    }
    severity, confidence = classify(doc, doc_id)
    alert: dict[str, Any] = {
        "original_timestamp": get_field(doc, "@timestamp"),
        "replay": {"source_index": source_index, "speed": speed},
        "event": {k: v for k, v in event.items() if v is not None},
        "severity": severity,
        "confidence": confidence,
        "event_type": event_type_label(doc),
    }
    for out_key, path in (
        ("user", "user.name"),
        ("host", "host.name"),
        ("source_ip", "source.ip"),
        ("source_country", "source.geo.country_name"),
        ("scenario", "labels.scenario"),
        ("risk_level", "user.risk.calculated_level"),
        ("transaction_amount", "transaction.amount"),
        ("sourcetype", "splunk.sourcetype"),
    ):
        value = get_field(doc, path)
        if value is not None:
            alert[out_key] = value
    message = get_field(doc, "message")
    if isinstance(message, str) and message:
        alert["message"] = message[:500]
    return alert


def iter_events(
    es: Elasticsearch,
    index: str,
    start: datetime | None,
    end: datetime | None,
) -> Iterator[tuple[datetime, dict[str, Any], str]]:
    """Yield (timestamp, source_doc) in chronological order via PIT +
    search_after so pagination is stable across identical timestamps."""
    time_range: dict[str, str] = {}
    if start:
        time_range["gte"] = to_iso(start)
    if end:
        time_range["lte"] = to_iso(end)
    query: dict[str, Any] = {
        "bool": {
            # Docs whose timestamp never parsed can't be replayed on a clock.
            "filter": [{"exists": {"field": "@timestamp"}}]
            + ([{"range": {"@timestamp": time_range}}] if time_range else [])
        }
    }

    pit = es.open_point_in_time(index=index, keep_alive=PIT_KEEP_ALIVE)
    pit_id = pit["id"]
    search_after: list[Any] | None = None
    try:
        while True:
            resp = es.search(
                pit={"id": pit_id, "keep_alive": PIT_KEEP_ALIVE},
                query=query,
                sort=[{"@timestamp": "asc"}, {"_shard_doc": "asc"}],
                search_after=search_after,
                size=PAGE_SIZE,
                track_total_hits=False,
            )
            hits = resp["hits"]["hits"]
            if not hits:
                return
            pit_id = resp.get("pit_id", pit_id)
            for hit in hits:
                search_after = hit["sort"]
                ts_raw = get_field(hit["_source"], "@timestamp")
                try:
                    ts = parse_iso(str(ts_raw))
                except ValueError:
                    logger.warning("skipping unparseable @timestamp: %r", ts_raw)
                    continue
                yield ts, hit["_source"], hit["_id"]
    finally:
        try:
            es.close_point_in_time(id=pit_id)
        except Exception:
            pass


async def replay(args: argparse.Namespace, es: Elasticsearch) -> None:
    from aiokafka import AIOKafkaProducer

    producer: AIOKafkaProducer | None = None
    if not args.dry_run:
        bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092")
        producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap,
            value_serializer=lambda v: json.dumps(v, default=str).encode(),
            key_serializer=lambda k: k.encode() if k is not None else None,
            acks="all",
        )
        await producer.start()
        logger.info("kafka producer ready at %s (topic=%s)", bootstrap, args.topic)

    min_interval = 1.0 / args.max_eps if args.max_eps > 0 else 0.0
    dataset_start: datetime | None = args.start
    wall_start = time.monotonic()
    last_sent = 0.0
    published = 0
    capped = 0

    try:
        for ts, doc, doc_id in iter_events(es, args.index, args.start, args.end):
            if dataset_start is None:
                dataset_start = ts
                wall_start = time.monotonic()
                logger.info("dataset starts at %s", to_iso(dataset_start))

            due = wall_start + (ts - dataset_start).total_seconds() / args.speed
            paced = max(due, last_sent + min_interval)
            if paced > due:
                capped += 1
            delay = paced - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            last_sent = time.monotonic()

            alert = build_alert(doc, doc_id, args.index, args.speed)
            alert["@timestamp"] = to_iso(datetime.now(timezone.utc))
            key = alert.get("host") or alert.get("user")

            if producer is not None:
                await producer.send_and_wait(args.topic, alert, key=key)
            else:
                print(json.dumps(alert, default=str))

            published += 1
            if published % HEARTBEAT_EVERY == 0:
                logger.info(
                    "published %d events (dataset time %s, %d rate-capped)",
                    published, to_iso(ts), capped,
                )
            if args.limit and published >= args.limit:
                logger.info("reached --limit %d", args.limit)
                break
    finally:
        if producer is not None:
            await producer.stop()

    logger.info("done: %d events published, %d delayed by --max-eps cap", published, capped)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--index", default="synthetic-alerts",
                        help="Source Elasticsearch index (default: synthetic-alerts)")
    parser.add_argument("--topic", default=TOPIC,
                        help=f"Kafka topic to publish to (default: {TOPIC})")
    parser.add_argument("--start", type=parse_iso, default=None,
                        help="Dataset time to replay from, ISO-8601 "
                             "(default: earliest event in the index)")
    parser.add_argument("--end", type=parse_iso, default=None,
                        help="Dataset time to stop at (default: end of index)")
    parser.add_argument("--speed", type=float, default=60.0,
                        help="Time compression: dataset-seconds per wall-clock "
                             "second (default: 60)")
    parser.add_argument("--max-eps", type=float, default=10.0,
                        help="Hard cap on published events/second; 0 disables "
                             "(default: 10)")
    parser.add_argument("--limit", type=int, default=0,
                        help="Stop after N events (default: no limit)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print alerts to stdout instead of publishing")
    args = parser.parse_args()

    if args.speed <= 0:
        sys.exit("--speed must be > 0")

    user = os.environ.get("ELASTIC_USERNAME")
    password = os.environ.get("ELASTIC_PASSWORD")
    if not user or not password:
        sys.exit("ELASTIC_USERNAME and ELASTIC_PASSWORD must be set in the environment")

    es = Elasticsearch(ES_URL, basic_auth=(user, password), request_timeout=60)
    if not es.ping():
        sys.exit(f"Could not connect to Elasticsearch at {ES_URL}")
    if not es.indices.exists(index=args.index):
        sys.exit(f"Index '{args.index}' does not exist")

    try:
        asyncio.run(replay(args, es))
    except KeyboardInterrupt:
        logger.info("interrupted — stopping replay")


if __name__ == "__main__":
    main()

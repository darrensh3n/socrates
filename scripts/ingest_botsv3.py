#!/usr/bin/env python3
"""Bulk-load BOTSv3 NDJSON export into Elasticsearch.

Reads line-delimited Splunk export events (from ``export_botsv3.sh``),
normalizes a near-raw ECS-ish document shape, and streams them into the
``botsv3`` index via ``streaming_bulk``.

Usage:
    ELASTIC_USERNAME=elastic ELASTIC_PASSWORD=... \\
      python scripts/ingest_botsv3.py [--input PATH] [--reset] [--chunk-size N]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from elasticsearch import Elasticsearch
from elasticsearch.helpers import streaming_bulk

INDEX = "botsv3"
ES_URL = os.environ.get("ELASTIC_URL", "http://localhost:9200")
DEFAULT_INPUT = (
    Path(__file__).resolve().parent.parent / "data" / "botsv3" / "export" / "events.ndjson"
)

# Splunk metadata keys we promote; everything else goes under ``splunk``.
PROMOTED = {"_time", "host", "source", "sourcetype", "_raw", "index"}


def _to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_timestamp(value: Any) -> str | None:
    """Return ISO-8601 UTC timestamp from Splunk ``_time`` (epoch or string)."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return _to_iso(datetime.fromtimestamp(float(value), tz=timezone.utc))

    text = str(value).strip()
    try:
        return _to_iso(datetime.fromtimestamp(float(text), tz=timezone.utc))
    except ValueError:
        pass

    # Splunk export often emits: "2018-08-20 15:17:51.000 UTC"
    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f %Z",
        "%Y-%m-%d %H:%M:%S %Z",
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
    ):
        try:
            cleaned = text.replace("Z", "+0000") if "%z" in fmt else text
            return _to_iso(datetime.strptime(cleaned, fmt))
        except ValueError:
            continue

    # Last resort: strip trailing " UTC" and treat as naive UTC
    if text.endswith(" UTC"):
        body = text[: -len(" UTC")]
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return _to_iso(datetime.strptime(body, fmt))
            except ValueError:
                continue

    return text


def first_value(value: Any) -> Any:
    """Splunk multi-value fields often arrive as lists; take the first."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


def normalize(event: dict[str, Any]) -> dict[str, Any]:
    """Map a Splunk export row to a near-raw Elasticsearch document."""
    host = first_value(event.get("host"))
    source = first_value(event.get("source"))
    sourcetype = first_value(event.get("sourcetype"))
    raw = first_value(event.get("_raw"))
    index_name = first_value(event.get("index"))
    ts = parse_timestamp(first_value(event.get("_time")))

    doc: dict[str, Any] = {
        "event": {
            "kind": "event",
            "dataset": sourcetype,
            "original": raw,
        },
        "splunk": {
            "sourcetype": sourcetype,
            "index": index_name,
        },
        "labels": {
            "dataset": "botsv3",
            "source": "splunk_botsv3",
        },
    }
    if ts:
        doc["@timestamp"] = ts
    if host:
        doc["host"] = {"name": host}
    if source:
        doc["log"] = {"file": {"path": source}}
        doc["splunk"]["source"] = source
    if raw is not None:
        doc["message"] = raw if isinstance(raw, str) else str(raw)

    extras: dict[str, Any] = {}
    for key, value in event.items():
        if key in PROMOTED:
            continue
        # Skip Splunk internal underscored fields except we already handled _raw/_time
        if key.startswith("_"):
            continue
        extras[key] = first_value(value)
    if extras:
        doc["splunk"]["fields"] = extras

    return doc


def iter_actions(path: Path, index: str) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"Skipping line {lineno}: {exc}", file=sys.stderr)
                continue
            if not isinstance(event, dict):
                print(f"Skipping line {lineno}: not an object", file=sys.stderr)
                continue
            yield {"_index": index, "_source": normalize(event)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=f"NDJSON export path (default: {DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and recreate the index before loading",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=1000,
        help="streaming_bulk chunk size (default: 1000)",
    )
    parser.add_argument(
        "--index",
        default=INDEX,
        help=f"Target Elasticsearch index (default: {INDEX})",
    )
    args = parser.parse_args()

    user = os.environ.get("ELASTIC_USERNAME")
    password = os.environ.get("ELASTIC_PASSWORD")
    if not user or not password:
        sys.exit("ELASTIC_USERNAME and ELASTIC_PASSWORD must be set in the environment")

    if not args.input.is_file():
        sys.exit(
            f"Input not found: {args.input}\n"
            "Run ./scripts/export_botsv3.sh first (optionally with --max-events)."
        )

    es = Elasticsearch(ES_URL, basic_auth=(user, password), request_timeout=60)
    if not es.ping():
        sys.exit(f"Could not connect to Elasticsearch at {ES_URL}")

    if args.reset and es.indices.exists(index=args.index):
        print(f"Deleting existing index '{args.index}' ...")
        es.indices.delete(index=args.index)

    if not es.indices.exists(index=args.index):
        print(f"Creating index '{args.index}' ...")
        es.indices.create(
            index=args.index,
            mappings={
                "properties": {
                    "@timestamp": {"type": "date"},
                    "message": {"type": "text"},
                    "event": {
                        "properties": {
                            "original": {"type": "text", "index": False},
                            "dataset": {"type": "keyword"},
                            "kind": {"type": "keyword"},
                        }
                    },
                    "host": {"properties": {"name": {"type": "keyword"}}},
                    "log": {
                        "properties": {
                            "file": {"properties": {"path": {"type": "keyword"}}}
                        }
                    },
                    "splunk": {
                        "properties": {
                            "sourcetype": {"type": "keyword"},
                            "source": {"type": "keyword"},
                            "index": {"type": "keyword"},
                        }
                    },
                    "labels": {
                        "properties": {
                            "dataset": {"type": "keyword"},
                            "source": {"type": "keyword"},
                        }
                    },
                }
            },
        )

    # Count lines for progress (cheap for capped exports; full dumps may take a moment).
    total_lines = sum(1 for line in args.input.open("r", encoding="utf-8") if line.strip())
    print(f"Bulk loading {total_lines} events from {args.input} into '{args.index}' ...")

    sent = 0
    failed = 0
    for ok, info in streaming_bulk(
        es,
        iter_actions(args.input, args.index),
        chunk_size=args.chunk_size,
        raise_on_error=False,
        max_retries=3,
    ):
        sent += 1
        if not ok:
            failed += 1
            print(f"  bulk failure: {info}", file=sys.stderr)
        if sent % args.chunk_size == 0 or sent == total_lines:
            pct = (sent * 100 // total_lines) if total_lines else 100
            print(f"  ... {sent}/{total_lines} ({pct}%)")

    es.indices.refresh(index=args.index)
    indexed = es.count(index=args.index)["count"]

    print()
    print("Summary")
    print("-------")
    print(f"  exported lines processed: {sent}")
    print(f"  bulk failures:            {failed}")
    print(f"  documents in '{args.index}': {indexed}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()

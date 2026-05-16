#!/usr/bin/env python3
"""Smoke-test all ES|QL query builders against a live Elasticsearch cluster."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from elasticsearch import AsyncElasticsearch

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

import queries  # noqa: E402

BUILDERS: list[tuple[str, callable]] = [
    ("failed_logins", lambda: queries.failed_logins_query()),
    ("new_country_logins", lambda: queries.new_country_logins_query()),
    ("user_activity", lambda: queries.user_activity_query("alice.cooper")),
    ("wire_transfers", lambda: queries.wire_transfers_query()),
    ("brute_force", lambda: queries.brute_force_query()),
    ("mfa_push", lambda: queries.mfa_push_query()),
    ("rdp_enabled", lambda: queries.rdp_enabled_query()),
    ("service_account", lambda: queries.service_account_query()),
    ("phone_call", lambda: queries.phone_call_query()),
    ("high_risk_users", lambda: queries.high_risk_users_query()),
    ("recent_admin_actions", lambda: queries.recent_admin_actions_query()),
    (
        "correlated_events",
        lambda: queries.correlated_events_query("noah.patel", "2025-05-10T12:00:00Z"),
    ),
]


async def main() -> int:
    url = os.environ.get("ELASTIC_URL", "http://localhost:9200")
    user = os.environ.get("ELASTIC_USERNAME", "elastic")
    pw = os.environ.get("ELASTIC_PASSWORD")
    if not pw:
        print("ELASTIC_PASSWORD not set", file=sys.stderr)
        return 1

    es = AsyncElasticsearch(url, basic_auth=(user, pw), request_timeout=30)
    if not await es.ping():
        print(f"Cannot reach Elasticsearch at {url}", file=sys.stderr)
        await es.close()
        return 1

    failed = 0
    for name, fn in BUILDERS:
        q = fn()
        try:
            resp = await es.esql.query(**q)
            n = len(resp.get("values", []))
            print(f"OK   {name:25} rows={n}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name:25} {e}")

    await es.close()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

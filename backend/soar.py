"""SOAR dummy-execution layer: write confirmed actions to Elasticsearch.

Real SOAR integration (Okta, EDR, ticketing, etc.) is out of scope here.
This module writes one document per confirmed analyst action to the
``soar_actions`` index so the action is auditable and the analyst gets a
believable "done" response over the voice channel.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from es_client import get_es
from jira_client import create_ticket
from kafka_client import TOPIC_SOAR_ACTIONS, publish

logger = logging.getLogger(__name__)

SOAR_INDEX = "soar_actions"

_INDEX_MAPPING: dict[str, Any] = {
    "mappings": {
        "properties": {
            "action": {"type": "keyword"},
            "user": {"type": "keyword"},
            "@timestamp": {"type": "date"},
            "executed_by": {"type": "keyword"},
            "status": {"type": "keyword"},
            # Flattened keeps the per-action variable param shape searchable
            # without us having to maintain a strict mapping for every field.
            "params": {"type": "flattened"},
        }
    }
}


async def ensure_index() -> None:
    """Create soar_actions if missing. Idempotent — safe on every boot."""
    es = get_es()
    if await es.indices.exists(index=SOAR_INDEX):
        return
    await es.indices.create(index=SOAR_INDEX, body=_INDEX_MAPPING)
    logger.info("created %s index", SOAR_INDEX)


def _operator() -> str:
    return os.environ.get("SOAR_OPERATOR", "voice-analyst")


async def execute_action(intent: str, params: dict[str, Any]) -> str:
    """Record a confirmed action to ES; return the inject-ready text block."""
    doc = {
        "action": intent,
        "user": params.get("user"),
        "@timestamp": datetime.now(timezone.utc).isoformat(),
        "executed_by": _operator(),
        "status": "executed",
        "params": params,
    }
    try:
        # refresh=wait_for so the doc is visible to subsequent queries by
        # the time we tell the analyst "done" — important when an analyst
        # immediately asks "show recent SOAR actions" afterwards.
        resp = await get_es().index(
            index=SOAR_INDEX, document=doc, refresh="wait_for"
        )
        doc_id = resp.get("_id", "?")
    except Exception as e:
        logger.exception("soar action write failed intent=%s", intent)
        await publish(
            TOPIC_SOAR_ACTIONS,
            {**doc, "status": "failed", "error": str(e)},
            key=params.get("user") or intent,
        )
        return (
            f"SOC ACTION intent={intent} state=failed\n"
            f"error: {e}\n"
            "Tell the analyst the action could not be recorded."
        )

    await publish(
        TOPIC_SOAR_ACTIONS,
        {**doc, "es_doc_id": doc_id},
        key=params.get("user") or intent,
    )

    ticket = await create_ticket(intent, params, doc_id, doc["executed_by"])
    ticket_lines = ""
    if ticket:
        ticket_lines = (
            f"jira_key: {ticket['key']}\n"
            f"jira_url: {ticket['url']}\n"
            f"jira_summary: {ticket['summary']}\n"
        )

    return (
        f"SOC ACTION intent={intent} state=executed\n"
        f"id: {doc_id}\n"
        f"executed_by: {doc['executed_by']}\n"
        f"timestamp: {doc['@timestamp']}\n"
        + ticket_lines
        + "Action recorded. Tell the analyst the action is done; "
        + "include the Jira key if present."
    )

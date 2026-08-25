"""REST alerts feed: classify synthetic-alerts docs into severity-ranked Alert rows.

The synthetic-alerts index (scripts/generate.py) has no severity or confidence
field — those are derived here from event.action / labels.scenario /
user.risk.calculated_level so the frontend can rank and badge alerts. Mirror
any rule changes in frontend/app/lib/alertClassify.ts, which classifies the
same shape of data arriving live over the security.alerts Kafka topic.
"""

from __future__ import annotations

import hashlib
from typing import Any

from es_client import get_es

INDEX = "synthetic-alerts"

# How many of the most recent docs we rank over. Severity isn't a stored
# field, so a true global severity sort would mean scanning the whole index;
# ranking within a recent window keeps this endpoint cheap.
WINDOW = 500

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_BASE_CONFIDENCE = {"critical": 90, "high": 75, "medium": 55, "low": 25}


def _get(doc: dict[str, Any], key: str) -> Any:
    return doc.get(key)


def classify(doc: dict[str, Any], doc_id: str) -> tuple[str, int]:
    action = _get(doc, "event.action") or "unknown"
    scenario = _get(doc, "labels.scenario")
    risk = _get(doc, "user.risk.calculated_level")
    outcome = _get(doc, "event.outcome")
    user_type = _get(doc, "user.type")

    if action == "wire_transfer_approved":
        severity = "critical" if scenario else "high"
    elif action == "login_failed":
        severity = "critical" if scenario == "brute_force" else "medium"
    elif action == "rdp_enabled":
        severity = "critical" if scenario == "admin_rdp_anomaly" else "high"
    elif action == "login_success":
        if risk == "high":
            severity = "critical"
        elif risk == "medium":
            severity = "high"
        elif user_type == "service":
            severity = "medium"
        else:
            severity = "low"
    elif action == "mfa_push":
        severity = "high" if outcome == "failure" else "low"
    elif action == "phone_call_inbound":
        severity = "high"
    else:
        severity = "low"

    jitter = int(hashlib.md5(doc_id.encode()).hexdigest(), 16) % 10
    confidence = min(99, _BASE_CONFIDENCE[severity] + jitter)
    return severity, confidence


_EVENT_TYPE_LABELS = {
    "wire_transfer_approved": "Wire transfer anomaly",
    "login_failed": "Failed login",
    "rdp_enabled": "RDP anomaly",
    "mfa_push": "MFA push",
    "phone_call_inbound": "Inbound call — possible vishing",
}


def event_type_label(doc: dict[str, Any]) -> str:
    action = _get(doc, "event.action") or "unknown"
    scenario = _get(doc, "labels.scenario")
    risk = _get(doc, "user.risk.calculated_level")
    if action == "login_failed" and scenario == "brute_force":
        return "Brute force login"
    if action == "login_success" and risk:
        return "New country login"
    return _EVENT_TYPE_LABELS.get(action, action.replace("_", " ").title())


def _to_alert(doc: dict[str, Any], doc_id: str) -> dict[str, Any]:
    severity, confidence = classify(doc, doc_id)
    return {
        "id": doc_id,
        "severity": severity,
        "username": _get(doc, "user.name") or "unknown",
        "eventType": event_type_label(doc),
        "sourceIp": _get(doc, "source.ip") or "",
        "country": _get(doc, "source.geo.country_name") or "",
        "timestamp": _get(doc, "@timestamp") or "",
        "confidence": confidence,
    }


async def fetch_alerts(limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    """Recent alerts ranked severity desc, timestamp desc, then paginated."""
    es = get_es()
    resp = await es.search(
        index=INDEX,
        size=WINDOW,
        sort=[{"@timestamp": "desc"}],
        query={"match_all": {}},
    )
    alerts = [_to_alert(hit["_source"], hit["_id"]) for hit in resp["hits"]["hits"]]

    # Stable sorts compose: timestamp-desc first, then severity groups keep
    # their internal timestamp order.
    alerts.sort(key=lambda a: a["timestamp"], reverse=True)
    alerts.sort(key=lambda a: SEVERITY_ORDER[a["severity"]])

    total = len(alerts)
    return alerts[offset : offset + limit], total

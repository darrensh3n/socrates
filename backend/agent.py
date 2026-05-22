"""LangGraph routing agent: transcript -> intent -> ES|QL -> summary.

Graph: classify (Groq, JSON-mode) -> {query | fallback} -> END.

``route_intent(transcript)`` is the single entry point used by the voice
bridge in main.py. It always returns a plain-text block ready to inject
as a system message; failures are caught and surfaced as text rather
than raised, so the Realtime model still produces a spoken reply.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, TypedDict

from groq import AsyncGroq
from langgraph.graph import END, StateGraph

import queries
from es_client import get_es

logger = logging.getLogger(__name__)

GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

# intent -> (builder, allowed param keys). Restricting params guards
# against the classifier hallucinating fields the builder rejects.
INTENTS: dict[str, tuple[Callable[..., dict], tuple[str, ...]]] = {
    "failed_logins": (queries.failed_logins_query, ("user", "hours")),
    "new_country_logins": (queries.new_country_logins_query, ("user",)),
    "user_activity": (queries.user_activity_query, ("user", "hours")),
    "wire_transfers": (queries.wire_transfers_query, ("hours", "user")),
    "brute_force": (queries.brute_force_query, ("threshold", "minutes")),
    "mfa_push": (queries.mfa_push_query, ("user", "hours")),
    "rdp_enabled": (queries.rdp_enabled_query, ("hours",)),
    "service_account": (queries.service_account_query, ("hours",)),
    "phone_call": (queries.phone_call_query, ("user", "hours")),
    "high_risk_users": (queries.high_risk_users_query, ()),
    "recent_admin_actions": (queries.recent_admin_actions_query, ("hours",)),
    "correlated_events": (
        queries.correlated_events_query,
        ("user", "timestamp", "window_seconds"),
    ),
}

# SOAR action intents. Classification-only for now; execution wired in a
# later task. Values are the allowed param keys for each action.
ACTIONS: dict[str, tuple[str, ...]] = {
    "lock_account": ("user",),
    "freeze_transaction": ("user", "transaction_amount", "currency"),
    "revoke_session": ("user",),
    "block_ip": ("ip", "duration_minutes"),
    "force_password_reset": ("user",),
    "open_case": ("user", "severity", "summary"),
    "disable_service_account": ("account",),
    "add_watchlist": ("user",),
    "notify_user": ("user", "channel", "message"),
}

# Post-processing hints surfaced from queries.py docstrings — passed to
# the Realtime model so it knows the raw rows still need interpretation.
INTENT_NOTES: dict[str, str] = {
    "new_country_logins": (
        "post: compare each user's recent country against their historical mode "
        "to flag first-time-from-country logins."
    ),
    "mfa_push": "post: flag failed pushes or pushes from unfamiliar source IPs.",
    "rdp_enabled": (
        "post: diff host list against historical baseline; treat hosts with "
        "labels.scenario == 'admin_rdp_anomaly' as suspicious."
    ),
}

CLASSIFIER_SYSTEM = """You map a SOC analyst's spoken request to one investigation (query) intent or one response (action) intent.

Return JSON only: {"intent": "<name>", "params": { ... }}.

Valid query intents and params:
- failed_logins {user?: str, hours?: int=1}
- new_country_logins {user?: str}
- user_activity {user: str (required), hours?: int=1}
- wire_transfers {hours?: int=24, user?: str}
- brute_force {threshold?: int=10, minutes?: int=10}
- mfa_push {user?: str, hours?: int=1}
- rdp_enabled {hours?: int=24}
- service_account {hours?: int=24}
- phone_call {user?: str, hours?: int=24}
- high_risk_users {}
- recent_admin_actions {hours?: int=4}
- correlated_events {user: str, timestamp: ISO-8601 str, window_seconds?: int=60}

Valid action intents and params:
- lock_account {user: str (required)}  — disable/lock/suspend a user account
- freeze_transaction {user?: str, transaction_amount?: number, currency?: str}  — block/freeze/hold a wire or transaction
- revoke_session {user: str (required)}  — kill/revoke/sign-out active sessions for a user
- block_ip {ip: str (required), duration_minutes?: int}  — block a source IP at the network edge
- force_password_reset {user: str (required)}  — force the user to reset their password on next login
- open_case {user?: str, severity?: "low"|"medium"|"high"|"critical", summary?: str}  — open or escalate an incident case in the ticketing system
- disable_service_account {account: str (required)}  — disable a non-human service/automation account
- add_watchlist {user: str (required)}  — add a user to the heightened-monitoring watchlist (no lockout)
- notify_user {user: str (required), channel?: "sms"|"email"|"phone", message?: str}  — send an out-of-band confirmation to the user

Rules:
- Omit params the analyst did not specify; the builder applies defaults.
- "user.name" values look like first.last (e.g. alice.cooper) — convert "Alice Cooper" to "alice.cooper".
- transaction_amount is a number (e.g. 25000); currency is an ISO-4217 code (e.g. "USD", "EUR").
- ip is a literal IPv4/IPv6 address; do not invent one if the analyst did not say it.
- account is a service account identifier (e.g. svc-backup, svc.payments) — keep the exact form the analyst used.
- severity maps phrases like "p1/critical" -> "critical", "p2/high" -> "high"; otherwise omit.
- Prefer an action intent when the analyst issues an imperative response ("lock", "freeze", "revoke", "block", "kill", "reset", "open a case", "escalate", "disable", "watch", "notify", "call"); prefer a query intent when they are asking for data ("show", "list", "any", "check").
- If the request does not match any intent, return {"intent": "unknown", "params": {}}.
- Do not invent users, timestamps, amounts, IPs, or thresholds.
"""


class AgentState(TypedDict, total=False):
    transcript: str
    intent: str
    params: dict[str, Any]
    result: str


def _allowed_keys(intent: str) -> tuple[str, ...] | None:
    if intent in INTENTS:
        return INTENTS[intent][1]
    if intent in ACTIONS:
        return ACTIONS[intent]
    return None


def _filter_params(intent: str, raw: dict[str, Any]) -> dict[str, Any]:
    allowed = _allowed_keys(intent) or ()
    out: dict[str, Any] = {}
    for k in allowed:
        if k in raw and raw[k] not in (None, ""):
            out[k] = raw[k]
    return out


async def classify_node(state: AgentState) -> AgentState:
    transcript = (state.get("transcript") or "").strip()
    if not transcript:
        return {"intent": "unknown", "params": {}}

    client = AsyncGroq()
    try:
        resp = await client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": CLASSIFIER_SYSTEM},
                {"role": "user", "content": transcript},
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=300,
        )
    except Exception as e:
        logger.exception("groq classify failed")
        return {"intent": "unknown", "params": {"_error": str(e)}}

    raw = resp.choices[0].message.content or "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("classifier non-JSON output: %r", raw)
        return {"intent": "unknown", "params": {}}

    intent = data.get("intent")
    params = data.get("params") or {}
    if intent not in INTENTS and intent not in ACTIONS:
        return {"intent": "unknown", "params": {}}
    return {"intent": intent, "params": _filter_params(intent, params)}


def _summarize(intent: str, columns: list[str], rows: list[list[Any]]) -> str:
    count = len(rows)
    header = f"SOC DATA intent={intent} rows={count}"
    if count == 0:
        return header + "\nNo matching events in the configured window."

    lines = [header, "columns: " + ", ".join(columns)]
    # Truncate row payload so the Realtime model isn't drowned by 100+
    # JSON lines; the spoken reply only needs salient examples.
    for r in rows[:25]:
        lines.append(json.dumps(dict(zip(columns, r)), default=str))
    if count > 25:
        lines.append(f"... {count - 25} more rows omitted")
    if note := INTENT_NOTES.get(intent):
        lines.append(note)
    return "\n".join(lines)


async def query_node(state: AgentState) -> AgentState:
    intent = state["intent"]
    params = state.get("params") or {}
    builder, _ = INTENTS[intent]
    try:
        q = builder(**params)
    except TypeError as e:
        logger.warning("builder rejected params %s: %s", params, e)
        return {"result": f"SOC DATA intent={intent} error: bad params ({e})"}

    try:
        resp = await get_es().esql.query(**q)
    except Exception as e:
        logger.exception("esql query failed for intent=%s", intent)
        return {"result": f"SOC DATA intent={intent} error: {e}"}

    cols = [c["name"] for c in resp.get("columns", [])]
    rows = resp.get("values", [])
    return {"result": _summarize(intent, cols, rows)}


async def fallback_node(state: AgentState) -> AgentState:
    transcript = state.get("transcript") or ""
    return {
        "result": (
            "SOC DATA intent=unknown\n"
            f"transcript: {transcript[:200]}\n"
            "No matching investigation primitive. Ask the analyst to rephrase "
            "(e.g. failed logins, brute force, wire transfers, MFA pushes, "
            "RDP enabled, high-risk users)."
        )
    }


def _route(state: AgentState) -> str:
    return "query" if state.get("intent") in INTENTS else "fallback"


def _build_graph():
    g = StateGraph(AgentState)
    g.add_node("classify", classify_node)
    g.add_node("query", query_node)
    g.add_node("fallback", fallback_node)
    g.set_entry_point("classify")
    g.add_conditional_edges("classify", _route, {"query": "query", "fallback": "fallback"})
    g.add_edge("query", END)
    g.add_edge("fallback", END)
    return g.compile()


_GRAPH = _build_graph()


async def route_intent(transcript: str) -> str:
    """Run the agent end-to-end. Always returns a text block; never raises."""
    try:
        final = await _GRAPH.ainvoke({"transcript": transcript})
        return final.get("result") or "SOC DATA: empty agent result."
    except Exception as e:
        logger.exception("route_intent failed")
        return f"SOC DATA: agent error: {e}"

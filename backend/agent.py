"""Routing agent: transcript -> intent -> {ES|QL query | SOAR action} -> text.

Pipeline: classify (Groq, JSON-mode) -> branch on intent kind.

``route_intent(transcript)`` is the single entry point used by the voice
bridge in main.py. It returns a ``RouteResult`` (kind, intent, params,
text) so the bridge can manage cross-turn state for action confirmations.
Failures are caught and surfaced as text rather than raised, so the
Realtime model still produces a spoken reply.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, TypedDict

from groq import AsyncGroq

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

# Required params per action. Missing required fields short-circuit to a
# "missing" prompt instead of asking the analyst to confirm a half-formed
# command.
ACTION_REQUIRED: dict[str, tuple[str, ...]] = {
    "lock_account": ("user",),
    "freeze_transaction": (),
    "revoke_session": ("user",),
    "block_ip": ("ip",),
    "force_password_reset": ("user",),
    "open_case": (),
    "disable_service_account": ("account",),
    "add_watchlist": ("user",),
    "notify_user": ("user",),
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


class RouteResult(TypedDict):
    kind: str  # "query" | "action" | "action_missing" | "unknown"
    intent: str
    params: dict[str, Any]
    text: str


def missing_required(intent: str, params: dict[str, Any]) -> tuple[str, ...]:
    req = ACTION_REQUIRED.get(intent, ())
    return tuple(k for k in req if not params.get(k))


def confirmation_text(intent: str, params: dict[str, Any]) -> str:
    """Short verbal prompt the model speaks back to the analyst verbatim."""
    user = params.get("user")
    if intent == "lock_account":
        return f"Locking account for {user} — confirm?"
    if intent == "freeze_transaction":
        amt = params.get("transaction_amount")
        cur = params.get("currency")
        target = (
            f"{amt} {cur}".strip() if amt and cur
            else f"{amt}" if amt
            else "transaction"
        )
        if user:
            return f"Freezing {target} for {user} — confirm?"
        return f"Freezing {target} — confirm?"
    if intent == "revoke_session":
        return f"Revoking active sessions for {user} — confirm?"
    if intent == "block_ip":
        ip = params.get("ip")
        dur = params.get("duration_minutes")
        suffix = f" for {dur} minutes" if dur else ""
        return f"Blocking IP {ip}{suffix} — confirm?"
    if intent == "force_password_reset":
        return f"Forcing password reset for {user} — confirm?"
    if intent == "open_case":
        sev = params.get("severity")
        sev_part = f" {sev}-severity" if sev else ""
        user_part = f" for {user}" if user else ""
        return f"Opening{sev_part} case{user_part} — confirm?"
    if intent == "disable_service_account":
        return f"Disabling service account {params.get('account')} — confirm?"
    if intent == "add_watchlist":
        return f"Adding {user} to watchlist — confirm?"
    if intent == "notify_user":
        ch = params.get("channel") or "preferred channel"
        return f"Notifying {user} via {ch} — confirm?"
    return f"Executing {intent} — confirm?"


# Yes/no patterns. NO checked first so "no, don't do it" doesn't fall
# through to a YES match on a stray "do it". Word-boundary regex avoids
# matching "okay" inside "smokay" etc.
_NO_RE = re.compile(
    r"\b(no|nope|nah|abort|cancel|stop|don't|do\s+not|negative|never\s*mind)\b"
)
_YES_RE = re.compile(
    r"\b(yes|yeah|yep|yup|confirm(?:ed)?|proceed|go\s+ahead|do\s+it|affirmative|ok(?:ay)?)\b"
)


def parse_yes_no(transcript: str) -> str | None:
    t = transcript.lower()
    if _NO_RE.search(t):
        return "no"
    if _YES_RE.search(t):
        return "yes"
    return None


def action_execute_stub(intent: str, params: dict[str, Any]) -> str:
    """Placeholder for actual SOAR dispatch — Task 3 replaces this."""
    return (
        f"SOC ACTION intent={intent} state=executed\n"
        f"params: {json.dumps(params, default=str)}\n"
        "Stub: backend dispatch not yet wired. Tell the analyst the action "
        "was acknowledged and would have been dispatched."
    )


def _confirm_block(intent: str, params: dict[str, Any]) -> str:
    return (
        f"SOC ACTION intent={intent} state=confirm\n"
        f"prompt: {confirmation_text(intent, params)}\n"
        "Speak the prompt above verbatim, then stop. Wait for the analyst's "
        "explicit yes or no. Nothing has executed yet."
    )


def _missing_block(intent: str, params: dict[str, Any], missing: tuple[str, ...]) -> str:
    return (
        f"SOC ACTION intent={intent} state=missing\n"
        f"missing: {', '.join(missing)}\n"
        f"known_params: {json.dumps(params, default=str)}\n"
        "Tell the analyst which field is missing and ask them to repeat the "
        "command with that field specified."
    )


def _unknown_block(transcript: str) -> str:
    return (
        "SOC DATA intent=unknown\n"
        f"transcript: {transcript[:200]}\n"
        "No matching investigation or action primitive. Ask the analyst to "
        "rephrase (e.g. failed logins, brute force, wire transfers, MFA "
        "pushes, RDP enabled, high-risk users, lock account, freeze "
        "transaction, block IP)."
    )


def awaiting_block(intent: str, params: dict[str, Any]) -> str:
    """Re-prompt block when the analyst's reply did not parse as yes/no."""
    return (
        f"SOC ACTION intent={intent} state=awaiting\n"
        f"prompt: {confirmation_text(intent, params)}\n"
        "Analyst response did not parse as yes or no. Re-ask the prompt and "
        "wait for an explicit yes or no."
    )


def aborted_block(intent: str) -> str:
    return (
        f"SOC ACTION intent={intent} state=aborted\n"
        "Tell the analyst the action was cancelled."
    )


async def route_intent(transcript: str) -> RouteResult:
    """Classify the transcript and produce a ready-to-inject text block.

    For action intents this only stages a confirmation prompt — execution is
    the caller's responsibility once the analyst confirms.
    """
    try:
        state = await classify_node({"transcript": transcript})
        intent = state.get("intent", "unknown")
        params = state.get("params") or {}

        if intent in INTENTS:
            qstate = await query_node({"intent": intent, "params": params})
            return RouteResult(
                kind="query",
                intent=intent,
                params=params,
                text=qstate.get("result") or "SOC DATA: empty query result.",
            )

        if intent in ACTIONS:
            missing = missing_required(intent, params)
            if missing:
                return RouteResult(
                    kind="action_missing",
                    intent=intent,
                    params=params,
                    text=_missing_block(intent, params, missing),
                )
            return RouteResult(
                kind="action",
                intent=intent,
                params=params,
                text=_confirm_block(intent, params),
            )

        return RouteResult(
            kind="unknown",
            intent="unknown",
            params={},
            text=_unknown_block(transcript),
        )
    except Exception as e:
        logger.exception("route_intent failed")
        return RouteResult(
            kind="unknown",
            intent="unknown",
            params={},
            text=f"SOC DATA: agent error: {e}",
        )

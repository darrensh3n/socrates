"""Jira ticket creation + LLM-generated incident summary.

Called from soar.execute_action after the action doc lands in ES. Failures
here are non-fatal — the action already executed and is audited in
``soar_actions``; the ticket is escalation tooling, not a hard dependency.

Summary model is Groq for dev (free + fast). Swap to Anthropic for prod by
re-pointing ``summarize_incident`` at the Anthropic SDK — system prompt is
identical so the replacement is mechanical.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from groq import AsyncGroq

logger = logging.getLogger(__name__)

SUMMARY_MODEL = os.environ.get("JIRA_SUMMARY_MODEL", "llama-3.3-70b-versatile")

_SUMMARY_SYSTEM = (
    "You write one-paragraph incident summaries for a SOC Jira ticket. "
    "Style: 3-4 sentences, plain English, declarative, past tense. Lead "
    "with what action was taken and on whom or what, then the apparent "
    "trigger or context, then any follow-up the analyst should consider. "
    "Do not speculate beyond the supplied fields. Do not invent IPs, "
    "users, transaction amounts, or timestamps. Do not include greetings, "
    "sign-offs, bullet points, or markdown."
)

_groq_client: AsyncGroq | None = None


def _groq() -> AsyncGroq:
    global _groq_client
    if _groq_client is None:
        _groq_client = AsyncGroq()
    return _groq_client


async def summarize_incident(
    intent: str, params: dict[str, Any], doc_id: str, executed_by: str
) -> str:
    """One-paragraph incident summary for the Jira description."""
    user_block = (
        f"Action: {intent}\n"
        f"Parameters: {params}\n"
        f"Operator: {executed_by}\n"
        f"SOAR doc id: {doc_id}\n"
        "Write the summary paragraph."
    )
    try:
        resp = await _groq().chat.completions.create(
            model=SUMMARY_MODEL,
            messages=[
                {"role": "system", "content": _SUMMARY_SYSTEM},
                {"role": "user", "content": user_block},
            ],
            temperature=0.3,
            max_tokens=300,
        )
        text = resp.choices[0].message.content or ""
        return text.strip() or _fallback_summary(intent, params, doc_id, executed_by)
    except Exception as e:
        logger.exception("summary call failed intent=%s", intent)
        return _fallback_summary(intent, params, doc_id, executed_by, error=str(e))


def _fallback_summary(
    intent: str,
    params: dict[str, Any],
    doc_id: str,
    executed_by: str,
    error: str | None = None,
) -> str:
    base = (
        f"Automated SOC action recorded. Action: {intent}. "
        f"Parameters: {params}. Operator: {executed_by}. "
        f"SOAR doc id: {doc_id}."
    )
    if error:
        base += f" (Summary generation failed: {error})"
    return base


def _adf(text: str) -> dict[str, Any]:
    """Atlassian Document Format wrapper for a single paragraph."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": text}]}
        ],
    }


def _summary_line(intent: str, params: dict[str, Any]) -> str:
    target = params.get("user") or params.get("account") or params.get("ip")
    line = f"SOC action: {intent}" + (f" — {target}" if target else "")
    return line[:240]


async def create_ticket(
    intent: str, params: dict[str, Any], doc_id: str, executed_by: str
) -> dict[str, Any] | None:
    """POST a Task ticket to the SOC project. Returns {key, url, summary} on
    success, None on failure or missing config. Failures are logged but
    never raised so the SOAR write path stays best-effort."""
    base = os.environ.get("JIRA_BASE_URL")
    email = os.environ.get("JIRA_EMAIL")
    token = os.environ.get("JIRA_API_TOKEN")
    project = os.environ.get("JIRA_PROJECT_KEY")
    if not (base and email and token and project):
        logger.warning(
            "jira creds incomplete; skipping ticket creation "
            "(set JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY)"
        )
        return None

    description = await summarize_incident(intent, params, doc_id, executed_by)
    body = {
        "fields": {
            "project": {"key": project},
            "summary": _summary_line(intent, params),
            "issuetype": {"name": "Task"},
            "description": _adf(description),
        }
    }

    url = base.rstrip("/") + "/rest/api/3/issue"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(url, auth=(email, token), json=body)
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPStatusError as e:
        logger.error(
            "jira create_ticket %s: %s",
            e.response.status_code,
            e.response.text[:500],
        )
        return None
    except Exception:
        logger.exception("jira create_ticket failed")
        return None

    key = data.get("key", "?")
    return {
        "key": key,
        "url": f"{base.rstrip('/')}/browse/{key}",
        "summary": description,
    }

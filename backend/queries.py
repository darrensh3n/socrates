"""ES|QL query builders for SOC investigation primitives.

Each function returns ``{"query": str, "params": list}`` ready to pass to
``AsyncElasticsearch.esql.query(**q)``. User-supplied strings travel via
named params (``?name``) to avoid ES|QL injection. Numeric time windows
are formatted into the query — ES|QL time-interval literals must be
constants, not parameters.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

INDEX = "botsv3"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def failed_logins_query(user: str | None = None, hours: int = 1) -> dict:
    params: list = []
    where = [f'`event.action` == "login_failed"', f"@timestamp > NOW() - {int(hours)} hours"]
    if user:
        where.append("`user.name` == ?user")
        params.append({"user": user})
    query = f"""
FROM {INDEX}
| WHERE {' AND '.join(where)}
| KEEP @timestamp, `user.name`, `source.ip`, `source.geo.country_name`, `host.name`, `event.outcome`
| SORT @timestamp DESC
| LIMIT 100
""".strip()
    return {"query": query, "params": params}


def new_country_logins_query(user: str | None = None) -> dict:
    """Successful logins per user+country in last 24h.

    ES|QL has no cross-row join against a historical home-country profile,
    so this returns the raw user/country breakdown. Caller compares each
    user's recent country against their historical mode.
    """
    params: list = []
    where = ['`event.action` == "login_success"', "@timestamp > NOW() - 24 hours"]
    if user:
        where.append("`user.name` == ?user")
        params.append({"user": user})
    query = f"""
FROM {INDEX}
| WHERE {' AND '.join(where)}
| STATS count = COUNT(*), latest = MAX(@timestamp), ips = VALUES(`source.ip`)
    BY `user.name`, `source.geo.country_name`
| SORT `user.name` ASC, count DESC
| LIMIT 200
""".strip()
    return {"query": query, "params": params}


def user_activity_query(user: str, hours: int = 1) -> dict:
    query = f"""
FROM {INDEX}
| WHERE `user.name` == ?user AND @timestamp > NOW() - {int(hours)} hours
| KEEP @timestamp, `event.action`, `event.category`, `event.outcome`,
       `source.ip`, `source.geo.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 200
""".strip()
    return {"query": query, "params": [{"user": user}]}


def wire_transfers_query(hours: int = 24, user: str | None = None) -> dict:
    params: list = []
    where = [
        '`event.action` == "wire_transfer_approved"',
        f"@timestamp > NOW() - {int(hours)} hours",
    ]
    if user:
        where.append("`user.name` == ?user")
        params.append({"user": user})
    query = f"""
FROM {INDEX}
| WHERE {' AND '.join(where)}
| KEEP @timestamp, `user.name`, `event.action`, `source.ip`,
       `source.geo.country_name`, `host.name`,
       `transaction.amount`, `transaction.currency`
| SORT @timestamp DESC
| LIMIT 100
""".strip()
    return {"query": query, "params": params}


def brute_force_query(threshold: int = 10, minutes: int = 10) -> dict:
    query = f"""
FROM {INDEX}
| WHERE `event.action` == "login_failed" AND @timestamp > NOW() - {int(minutes)} minutes
| STATS failures = COUNT(*),
        latest = MAX(@timestamp),
        first_seen = MIN(@timestamp),
        ips = VALUES(`source.ip`),
        countries = VALUES(`source.geo.country_name`)
    BY `user.name`
| WHERE failures > {int(threshold)}
| SORT failures DESC
| LIMIT 50
""".strip()
    return {"query": query, "params": []}


def mfa_push_query(user: str | None = None, hours: int = 1) -> dict:
    """MFA push events. Caller flags failed pushes / unfamiliar IPs."""
    params: list = []
    where = [
        '`event.action` == "mfa_push"',
        f"@timestamp > NOW() - {int(hours)} hours",
    ]
    if user:
        where.append("`user.name` == ?user")
        params.append({"user": user})
    query = f"""
FROM {INDEX}
| WHERE {' AND '.join(where)}
| KEEP @timestamp, `user.name`, `event.action`, `event.outcome`,
       `source.ip`, `source.geo.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 100
""".strip()
    return {"query": query, "params": params}


def rdp_enabled_query(hours: int = 24) -> dict:
    """RDP enable events. Caller diffs host list against historical baseline
    using labels.scenario / host.name."""
    query = f"""
FROM {INDEX}
| WHERE (`event.action` == "rdp_enabled"
        OR `labels.scenario` == "admin_rdp_anomaly")
   AND @timestamp > NOW() - {int(hours)} hours
| KEEP @timestamp, `user.name`, `host.name`, `source.ip`,
       `labels.scenario`, `event.action`, `event.category`
| SORT @timestamp DESC
| LIMIT 100
""".strip()
    return {"query": query, "params": []}


def service_account_query(hours: int = 24) -> dict:
    query = f"""
FROM {INDEX}
| WHERE `user.type` == "service"
   AND `event.category` == "authentication"
   AND @timestamp > NOW() - {int(hours)} hours
| KEEP @timestamp, `user.name`, `event.action`, `event.outcome`,
       `source.ip`, `source.geo.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 200
""".strip()
    return {"query": query, "params": []}


def phone_call_query(user: str | None = None, hours: int = 24) -> dict:
    """Inbound phone call events — foundation for vishing correlation."""
    params: list = []
    where = [
        '`event.action` == "phone_call_inbound"',
        f"@timestamp > NOW() - {int(hours)} hours",
    ]
    if user:
        where.append("`user.name` == ?user")
        params.append({"user": user})
    query = f"""
FROM {INDEX}
| WHERE {' AND '.join(where)}
| KEEP @timestamp, `user.name`, `event.action`, `source.ip`,
       `source.phone.number`, `source.phone.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 100
""".strip()
    return {"query": query, "params": params}


def high_risk_users_query() -> dict:
    query = f"""
FROM {INDEX}
| WHERE `user.risk.calculated_level` IN ("high", "medium")
   AND @timestamp > NOW() - 24 hours
| STATS events = COUNT(*),
        latest = MAX(@timestamp),
        level = TOP(`user.risk.calculated_level`, 1, "desc"),
        actions = VALUES(`event.action`)
    BY `user.name`
| SORT events DESC
| LIMIT 50
""".strip()
    return {"query": query, "params": []}


def recent_admin_actions_query(hours: int = 4) -> dict:
    """Admin + service-account activity (admin.* names, svc_* accounts, user.type)."""
    query = f"""
FROM {INDEX}
| WHERE (`user.type` == "service"
        OR `user.name` LIKE "admin.*"
        OR `user.name` LIKE "svc_*")
   AND @timestamp > NOW() - {int(hours)} hours
| KEEP @timestamp, `user.name`, `user.type`, `event.action`,
       `event.outcome`, `source.ip`, `host.name`
| SORT @timestamp DESC
| LIMIT 200
""".strip()
    return {"query": query, "params": []}


def correlated_events_query(
    user: str, timestamp: datetime | str, window_seconds: int = 60
) -> dict:
    """All events for ``user`` within ±window_seconds of ``timestamp``.

    Powers vishing correlation — pulls everything around the wire-transfer
    moment. ``timestamp`` accepts a datetime or ISO-8601 string.
    """
    if isinstance(timestamp, str):
        ts = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    else:
        ts = timestamp
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    delta = timedelta(seconds=int(window_seconds))
    start = _iso(ts - delta)
    end = _iso(ts + delta)
    query = f"""
FROM {INDEX}
| WHERE `user.name` == ?user
   AND @timestamp >= ?start
   AND @timestamp <= ?end
| KEEP @timestamp, `event.action`, `event.category`, `event.outcome`,
       `source.ip`, `source.geo.country_name`, `host.name`,
       `labels.scenario`, `transaction.amount`
| SORT @timestamp ASC
| LIMIT 500
""".strip()
    return {
        "query": query,
        "params": [{"user": user}, {"start": start}, {"end": end}],
    }

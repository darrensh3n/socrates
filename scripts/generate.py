#!/usr/bin/env python3
"""Generate synthetic ECS-format security events and bulk-load them into Elasticsearch.

Usage:
    ELASTIC_USERNAME=elastic ELASTIC_PASSWORD=... python generate.py [--events N] [--days D] [--reset] [--index NAME]
"""

import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone

from elasticsearch import Elasticsearch
from elasticsearch.helpers import streaming_bulk
from faker import Faker

# Default deliberately differs from the real BOTSv3 index ("botsv3") so a
# rerun of this generator can never mix synthetic events into — or, with
# --reset, delete — the ingested dataset.
INDEX = "synthetic-alerts"
ES_URL = "http://localhost:9200"

USERS = [
    "alice.cooper", "bob.jenkins", "carol.diaz", "dave.singh", "emma.lee",
    "frank.ng", "grace.tan", "henry.park", "iris.gomez", "jack.wong",
    "kate.morgan", "liam.brooks", "mia.zhang", "noah.patel", "olivia.kim",
    "peter.ross", "quinn.holt", "rachel.adams", "sean.flynn", "tina.young",
]
ADMINS = ["admin.lopez", "admin.chen"]
SERVICE_ACCOUNTS = ["svc_backup", "svc_sql", "svc_jenkins"]
FINANCE_USERS = ["mia.zhang", "noah.patel"]

HOME_COUNTRIES = {
    "United States": "US", "Canada": "CA", "United Kingdom": "GB",
    "Germany": "DE", "France": "FR", "Australia": "AU",
}

# Hosts reserved for scenario-only activity so they show no prior RDP history.
RESERVED_HOSTS = ["WIN-FIN-07", "WIN-HR-04"]
NORMAL_HOSTS = [f"WS-{i:03d}" for i in range(1, 31)]

faker = Faker()
Faker.seed(1337)
random.seed(1337)


def build_profiles():
    """Stable per-user attributes: home IP, home country, primary workstation."""
    profiles = {}
    for user in USERS + ADMINS + SERVICE_ACCOUNTS:
        country, code = random.choice(list(HOME_COUNTRIES.items()))
        profiles[user] = {
            "ip": faker.ipv4_public(),
            "country": country,
            "country_code": code,
            "host": random.choice(NORMAL_HOSTS),
        }
    return profiles


def fmt(ts):
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_event(action, ts, user, *, ip=None, country=None, code=None, host=None, **extra):
    doc = {
        "@timestamp": fmt(ts),
        "event.action": action,
        "event.kind": "event",
        "user.name": user,
    }
    if ip:
        doc["source.ip"] = ip
    if country:
        doc["source.geo.country_name"] = country
    if code:
        doc["source.geo.country_iso_code"] = code
    if host:
        doc["host.name"] = host
    doc.update(extra)
    return doc


def gen_login_success(profiles, ts):
    u = random.choice(USERS)
    p = profiles[u]
    return make_event("login_success", ts, u, ip=p["ip"], country=p["country"],
                      code=p["country_code"], host=p["host"],
                      **{"event.category": "authentication", "event.outcome": "success"})


def gen_login_failed(profiles, ts):
    u = random.choice(USERS)
    p = profiles[u]
    ip = faker.ipv4_public() if random.random() < 0.3 else p["ip"]
    return make_event("login_failed", ts, u, ip=ip, country=p["country"],
                      code=p["country_code"], host=p["host"],
                      **{"event.category": "authentication", "event.outcome": "failure"})


def gen_new_country_login(profiles, ts):
    u = random.choice(USERS)
    p = profiles[u]
    options = [(c, x) for c, x in HOME_COUNTRIES.items() if c != p["country"]]
    country, code = random.choice(options)
    return make_event("login_success", ts, u, ip=faker.ipv4_public(),
                      country=country, code=code, host=p["host"],
                      **{"event.category": "authentication", "event.outcome": "success",
                         "user.risk.calculated_level": "medium"})


def gen_mfa_push(profiles, ts):
    u = random.choice(USERS)
    p = profiles[u]
    outcome = random.choices(["success", "failure"], weights=[9, 1])[0]
    return make_event("mfa_push", ts, u, ip=p["ip"], country=p["country"],
                      code=p["country_code"], host=p["host"],
                      **{"event.category": "authentication", "event.outcome": outcome})


def gen_rdp_enabled(profiles, ts):
    u = random.choice(ADMINS)
    p = profiles[u]
    return make_event("rdp_enabled", ts, u, ip=p["ip"], country=p["country"],
                      code=p["country_code"], host=random.choice(NORMAL_HOSTS),
                      **{"event.category": "configuration", "event.outcome": "success"})


def gen_service_account_anomaly(profiles, ts):
    u = random.choice(SERVICE_ACCOUNTS)
    p = profiles[u]
    return make_event("login_success", ts, u, ip=faker.ipv4_public(),
                      country=p["country"], code=p["country_code"], host=p["host"],
                      **{"event.category": "authentication", "event.outcome": "success",
                         "user.type": "service"})


def gen_wire_transfer(profiles, ts):
    u = random.choice(FINANCE_USERS)
    p = profiles[u]
    return make_event("wire_transfer_approved", ts, u, ip=p["ip"],
                      country=p["country"], code=p["country_code"], host=p["host"],
                      **{"event.category": "transaction", "event.outcome": "success",
                         "transaction.amount": round(random.uniform(500, 25000), 2),
                         "transaction.currency": "USD"})


GENERATORS = [
    (gen_login_success,           "login_success",            0.55),
    (gen_login_failed,            "login_failed",             0.18),
    (gen_new_country_login,       "new_country_login",        0.04),
    (gen_mfa_push,                "mfa_push",                 0.15),
    (gen_rdp_enabled,             "rdp_enabled",              0.02),
    (gen_service_account_anomaly, "service_account_anomaly",  0.03),
    (gen_wire_transfer,           "wire_transfer_approved",   0.03),
]


def random_ts(start, end):
    return start + timedelta(seconds=random.uniform(0, (end - start).total_seconds()))


def seed_scenarios(profiles, start, end, counts):
    """Three detectable attack scenarios with known users + timestamps."""
    events = []

    # 1) Brute force into olivia.kim from Belarus, ending in a successful login.
    s1_t = random_ts(start, end - timedelta(hours=1))
    bad_ip = "193.42.11.4"
    for i in range(45):
        ts = s1_t + timedelta(seconds=i * 5 + random.uniform(0, 2))
        events.append(make_event(
            "login_failed", ts, "olivia.kim", ip=bad_ip, country="Belarus", code="BY",
            host=profiles["olivia.kim"]["host"],
            **{"event.category": "authentication", "event.outcome": "failure",
               "labels.scenario": "brute_force"}))
        counts["login_failed"] += 1
    success_ts = s1_t + timedelta(minutes=4, seconds=10)
    events.append(make_event(
        "login_success", success_ts, "olivia.kim", ip=bad_ip, country="Belarus", code="BY",
        host=profiles["olivia.kim"]["host"],
        **{"event.category": "authentication", "event.outcome": "success",
           "user.risk.calculated_level": "high",
           "labels.scenario": "brute_force"}))
    counts["new_country_login"] += 1

    # 2) admin.chen enables RDP on WIN-FIN-07 (a host with no prior RDP history).
    s2_t = random_ts(start, end)
    events.append(make_event(
        "rdp_enabled", s2_t, "admin.chen", ip=faker.ipv4_public(),
        country="Romania", code="RO", host="WIN-FIN-07",
        **{"event.category": "configuration", "event.outcome": "success",
           "labels.scenario": "admin_rdp_anomaly"}))
    counts["rdp_enabled"] += 1

    # 3) noah.patel approves a $48,500 wire 18s after a suspicious inbound call.
    s3_call = random_ts(start, end - timedelta(minutes=1))
    p = profiles["noah.patel"]
    events.append(make_event(
        "phone_call_inbound", s3_call, "noah.patel",
        ip=p["ip"], country=p["country"], code=p["country_code"], host=p["host"],
        **{"event.category": "communication", "event.outcome": "success",
           "source.phone.number": "+7-495-555-0142",
           "source.phone.country_name": "Russia",
           "labels.scenario": "vishing_wire_transfer"}))
    counts["phone_call_inbound"] = counts.get("phone_call_inbound", 0) + 1

    s3_wire = s3_call + timedelta(seconds=18)
    events.append(make_event(
        "wire_transfer_approved", s3_wire, "noah.patel",
        ip=p["ip"], country=p["country"], code=p["country_code"], host=p["host"],
        **{"event.category": "transaction", "event.outcome": "success",
           "transaction.amount": 48500.00, "transaction.currency": "USD",
           "labels.scenario": "vishing_wire_transfer"}))
    counts["wire_transfer_approved"] += 1

    return events


def actions(events, index):
    for e in events:
        yield {"_index": index, "_source": e}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--events", type=int, default=10000,
                   help="Number of random events to generate (default: 10000)")
    p.add_argument("--days", type=int, default=7,
                   help="Time window in days to spread events across (default: 7)")
    p.add_argument("--reset", action="store_true",
                   help="Delete and recreate the index before loading")
    p.add_argument("--index", default=INDEX,
                   help=f"Target Elasticsearch index (default: {INDEX})")
    args = p.parse_args()

    if args.index == "botsv3":
        sys.exit("Refusing to write synthetic events into 'botsv3' — that index "
                 "holds the real BOTSv3 dataset. Pick another --index.")

    user = os.environ.get("ELASTIC_USERNAME")
    password = os.environ.get("ELASTIC_PASSWORD")
    if not user or not password:
        sys.exit("ELASTIC_USERNAME and ELASTIC_PASSWORD must be set in the environment")

    es = Elasticsearch(ES_URL, basic_auth=(user, password), request_timeout=30)
    if not es.ping():
        sys.exit(f"Could not connect to Elasticsearch at {ES_URL}")

    if args.reset and es.indices.exists(index=args.index):
        print(f"Deleting existing index '{args.index}' ...")
        es.indices.delete(index=args.index)
    if not es.indices.exists(index=args.index):
        print(f"Creating index '{args.index}' ...")
        es.indices.create(index=args.index, mappings={
            "properties": {
                "source": {"properties": {"ip": {"type": "ip"}}},
            },
        })

    profiles = build_profiles()
    end = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    start = end - timedelta(days=args.days)

    counts = {name: 0 for _, name, _ in GENERATORS}
    weights = [w for _, _, w in GENERATORS]

    print(f"Generating {args.events} random events across {args.days} days "
          f"({fmt(start)} → {fmt(end)}) ...")
    random_events = []
    for _ in range(args.events):
        gen, name, _ = random.choices(GENERATORS, weights=weights)[0]
        random_events.append(gen(profiles, random_ts(start, end)))
        counts[name] += 1

    print("Seeding 3 attack scenarios ...")
    scenario_events = seed_scenarios(profiles, start, end, counts)

    all_events = random_events + scenario_events
    random.shuffle(all_events)
    total = len(all_events)
    print(f"Bulk loading {total} events into '{args.index}' ...")

    chunk = 1000
    sent = 0
    failed = 0
    for ok, _info in streaming_bulk(es, actions(all_events, args.index), chunk_size=chunk,
                                    raise_on_error=False, max_retries=3):
        sent += 1
        if not ok:
            failed += 1
        if sent % chunk == 0 or sent == total:
            pct = sent * 100 // total
            print(f"  ... {sent}/{total} ({pct}%)")

    es.indices.refresh(index=args.index)
    indexed = es.count(index=args.index)["count"]

    expected = sum(counts.values())
    print()
    print("Summary")
    print("-------")
    for name in sorted(counts):
        print(f"  {name:30s} {counts[name]:>6}")
    print(f"  {'TOTAL':30s} {expected:>6}")
    if failed:
        print(f"  {'(bulk failures)':30s} {failed:>6}")
    print()
    print(f"Documents in '{args.index}': {indexed}")
    if indexed >= expected:
        print("Index count matches generated event total.")
    else:
        print(f"WARNING: index count {indexed} is below expected {expected} — "
              f"check bulk error output above.")


if __name__ == "__main__":
    main()

# BOTSv3 data scripts

Load Splunk’s [Boss of the SOC v3](https://github.com/splunk/botsv3) dataset into the local Elasticsearch `botsv3` index.

BOTSv3 ships as a **pre-indexed Splunk app** (~320MB), not JSON. These scripts download it, export events via a temporary Splunk container, then bulk-ingest near-raw NDJSON into Elasticsearch.

## Prerequisites

- Docker (required for export; the Splunk image is amd64 — script uses `--platform linux/amd64`)
- Python deps: `pip install -r scripts/requirements.txt`
- Elasticsearch reachable at `http://localhost:9200` (e.g. `docker compose up -d elasticsearch`)
- `ELASTIC_USERNAME` / `ELASTIC_PASSWORD` set (same as Compose; username is usually `elastic`)

The export script starts a temporary Splunk container, **copies** the BOTSv3 app in with `docker cp` (bind-mounts break Splunk’s entrypoint chown on Docker Desktop), restarts Splunk, then streams search results to NDJSON.

## Quick start (capped smoke test)

```bash
./scripts/download_botsv3.sh
./scripts/export_botsv3.sh --max-events 1000
ELASTIC_USERNAME=elastic ELASTIC_PASSWORD="$ELASTIC_PASSWORD" \
  python scripts/ingest_botsv3.py --reset
```

## Full load

Omit `--max-events` (long runtime, large disk under `data/botsv3/export/`):

```bash
./scripts/export_botsv3.sh
ELASTIC_USERNAME=elastic ELASTIC_PASSWORD="$ELASTIC_PASSWORD" \
  python scripts/ingest_botsv3.py --reset
```

### Export filters

| Flag | Purpose |
|------|---------|
| `--max-events N` | Cap export size (recommended while iterating) |
| `--sourcetype NAME` | Restrict to one Splunk sourcetype |
| `--earliest` / `--latest` | Time window (default `0` … `now`) |
| `--output PATH` | NDJSON destination (default `data/botsv3/export/events.ndjson`) |
| `--keep-container` | Leave the temporary Splunk container running |

Optional env: `SPLUNK_IMAGE` (default `splunk/splunk:9.1`), `SPLUNK_PASSWORD`, `SPLUNK_PORT` (default `18089`).

## Synthetic data (unchanged)

`generate.py` still creates Faker-based ECS events for voice-agent demos. Prefer it when you need the synthetic `event.action` schema; use this BOTSv3 path for real dataset events. Do not mix both into the same index without understanding the schema differences — see [docs/elastic-schema.md](../docs/elastic-schema.md).

## Artifacts

All under `data/botsv3/` (gitignored): tarball, extracted apps, NDJSON export.

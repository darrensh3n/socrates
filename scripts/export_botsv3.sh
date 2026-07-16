#!/usr/bin/env bash
# Export BOTSv3 events from a temporary Splunk container to NDJSON.
#
# Prerequisites:
#   ./scripts/download_botsv3.sh
#   Docker available (amd64 image; uses --platform linux/amd64 on Apple Silicon)
#
# Usage:
#   ./scripts/export_botsv3.sh
#   ./scripts/export_botsv3.sh --max-events 1000
#   ./scripts/export_botsv3.sh --sourcetype wineventlog --max-events 5000
#   ./scripts/export_botsv3.sh --earliest 0 --latest now --output data/botsv3/export/events.ndjson
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${ROOT}/data/botsv3"
APPS_DIR="${DATA_DIR}/apps"
EXPORT_DIR="${DATA_DIR}/export"
OUTPUT="${EXPORT_DIR}/events.ndjson"

CONTAINER_NAME="socrates-botsv3-export"
SPLUNK_IMAGE="${SPLUNK_IMAGE:-splunk/splunk:9.1}"
SPLUNK_PASSWORD="${SPLUNK_PASSWORD:-Botsv3Export!}"
SPLUNK_PORT="${SPLUNK_PORT:-18089}"

MAX_EVENTS=""
SOURCETYPE=""
EARLIEST="0"
LATEST="now"
KEEP_CONTAINER=0

usage() {
  sed -n '2,14p' "$0"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --max-events) MAX_EVENTS="$2"; shift 2 ;;
    --sourcetype) SOURCETYPE="$2"; shift 2 ;;
    --earliest) EARLIEST="$2"; shift 2 ;;
    --latest) LATEST="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    --keep-container) KEEP_CONTAINER=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ! -d "${APPS_DIR}" ]] || [[ -z "$(ls -A "${APPS_DIR}" 2>/dev/null || true)" ]]; then
  echo "No extracted BOTSv3 app under ${APPS_DIR}." >&2
  echo "Run ./scripts/download_botsv3.sh first." >&2
  exit 1
fi

APP_SRC="$(find "${APPS_DIR}" -mindepth 1 -maxdepth 1 -type d | sort | head -1)"
if [[ -z "${APP_SRC}" ]]; then
  echo "Expected an app directory under ${APPS_DIR}, found none." >&2
  exit 1
fi
APP_NAME="$(basename "${APP_SRC}")"

mkdir -p "$(dirname "${OUTPUT}")"

cleanup() {
  if [[ "${KEEP_CONTAINER}" -eq 0 ]]; then
    docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
  echo "Removing existing container ${CONTAINER_NAME} ..."
  docker rm -f "${CONTAINER_NAME}" >/dev/null
fi

echo "Starting temporary Splunk (${SPLUNK_IMAGE}) ..."
# Do not bind-mount the app: the image entrypoint chowns /opt/splunk/etc/apps and
# fails on host-mounted volumes (Docker Desktop). Copy the app in after ready.
docker run -d \
  --name "${CONTAINER_NAME}" \
  --platform linux/amd64 \
  -p "${SPLUNK_PORT}:8089" \
  -e "SPLUNK_PASSWORD=${SPLUNK_PASSWORD}" \
  -e "SPLUNK_START_ARGS=--accept-license" \
  -e "SPLUNK_GENERAL_TERMS=--accept-sgt-current-at-splunk-com" \
  "${SPLUNK_IMAGE}" >/dev/null

wait_splunk() {
  local label="$1"
  echo "Waiting for Splunk (${label}) on localhost:${SPLUNK_PORT} ..."
  local ready=0
  for _ in $(seq 1 90); do
    if curl -sk -u "admin:${SPLUNK_PASSWORD}" \
      "https://127.0.0.1:${SPLUNK_PORT}/services/server/info?output_mode=json" \
      >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 5
  done
  if [[ "${ready}" -ne 1 ]]; then
    echo "Splunk did not become ready (${label}). Last logs:" >&2
    docker logs --tail 80 "${CONTAINER_NAME}" >&2 || true
    exit 1
  fi
  echo "Splunk is up (${label})."
}

wait_splunk "initial start"

echo "Copying ${APP_NAME} into container /opt/splunk/etc/apps/ ..."
docker cp "${APP_SRC}" "${CONTAINER_NAME}:/opt/splunk/etc/apps/${APP_NAME}"
docker exec -u 0 "${CONTAINER_NAME}" chown -R splunk:splunk \
  "/opt/splunk/etc/apps/${APP_NAME}"

echo "Restarting Splunk to load BOTSv3 index ..."
docker exec -u splunk "${CONTAINER_NAME}" \
  /opt/splunk/bin/splunk restart -f --accept-license --answer-yes --no-prompt \
  >/dev/null

wait_splunk "after restart"

# Give indexes a moment to mount pre-indexed buckets.
sleep 15

# Confirm the index is visible.
if ! curl -sk -u "admin:${SPLUNK_PASSWORD}" \
  "https://127.0.0.1:${SPLUNK_PORT}/services/data/indexes/botsv3?output_mode=json" \
  | grep -q '"name":"botsv3"'; then
  echo "Index botsv3 not found after install. Container apps:" >&2
  docker exec "${CONTAINER_NAME}" ls -la /opt/splunk/etc/apps >&2 || true
  exit 1
fi

SEARCH="search index=botsv3 earliest=${EARLIEST} latest=${LATEST}"
if [[ -n "${SOURCETYPE}" ]]; then
  SEARCH+=" sourcetype=\"${SOURCETYPE}\""
fi
if [[ -n "${MAX_EVENTS}" ]]; then
  SEARCH+=" | head ${MAX_EVENTS}"
fi
SEARCH+=" | fields _time, host, source, sourcetype, _raw, index"

echo "Exporting: ${SEARCH}"
echo "Writing NDJSON → ${OUTPUT}"

TMP_RAW="${OUTPUT}.raw"
curl -sk -u "admin:${SPLUNK_PASSWORD}" \
  "https://127.0.0.1:${SPLUNK_PORT}/services/search/v2/jobs/export" \
  --data-urlencode "search=${SEARCH}" \
  --data-urlencode "output_mode=json" \
  --data-urlencode "exec_mode=oneshot" \
  -o "${TMP_RAW}"

python3 - "${TMP_RAW}" "${OUTPUT}" <<'PY'
import json
import sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
count = 0
skipped = 0
with src.open("r", encoding="utf-8", errors="replace") as fin, dst.open(
    "w", encoding="utf-8"
) as fout:
    for line in fin:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        result = obj.get("result", obj)
        if not isinstance(result, dict):
            skipped += 1
            continue
        if not result.get("_raw") and not result.get("_time"):
            skipped += 1
            continue
        fout.write(json.dumps(result, ensure_ascii=False) + "\n")
        count += 1

print(f"Wrote {count} events ({skipped} lines skipped)")
if count == 0:
    sys.exit(2)
PY

rm -f "${TMP_RAW}"
echo "Export complete: ${OUTPUT}"
echo "Next: ELASTIC_USERNAME=elastic ELASTIC_PASSWORD=... python scripts/ingest_botsv3.py --reset"

#!/usr/bin/env bash
# Download Splunk BOTSv3, verify MD5, and extract the Splunk app layout.
#
# Usage:
#   ./scripts/download_botsv3.sh
#   ./scripts/download_botsv3.sh --force   # re-download even if tarball exists
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${ROOT}/data/botsv3"
TGZ="${DATA_DIR}/botsv3_data_set.tgz"
APPS_DIR="${DATA_DIR}/apps"
URL="https://botsdataset.s3.amazonaws.com/botsv3/botsv3_data_set.tgz"
EXPECTED_MD5="d7ccca99a01cff070dff3c139cdc10eb"

FORCE=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    -h|--help)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 1
      ;;
  esac
done

mkdir -p "${DATA_DIR}" "${APPS_DIR}"

md5_file() {
  local path="$1"
  if command -v md5sum >/dev/null 2>&1; then
    md5sum "${path}" | awk '{print $1}'
  elif command -v md5 >/dev/null 2>&1; then
    md5 -q "${path}"
  else
    echo "Need md5sum or md5 to verify the download" >&2
    exit 1
  fi
}

if [[ "${FORCE}" -eq 1 ]] || [[ ! -f "${TGZ}" ]]; then
  echo "Downloading BOTSv3 (~320MB) → ${TGZ}"
  curl -fL --progress-bar -o "${TGZ}.partial" "${URL}"
  mv "${TGZ}.partial" "${TGZ}"
else
  echo "Tarball already present: ${TGZ} (pass --force to re-download)"
fi

echo "Verifying MD5 ..."
ACTUAL="$(md5_file "${TGZ}")"
if [[ "${ACTUAL}" != "${EXPECTED_MD5}" ]]; then
  echo "MD5 mismatch: expected ${EXPECTED_MD5}, got ${ACTUAL}" >&2
  exit 1
fi
echo "MD5 OK (${ACTUAL})"

echo "Extracting into ${APPS_DIR} ..."
# Clear previous extract so we do not mix old/new layouts.
find "${APPS_DIR}" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
tar -xzf "${TGZ}" -C "${APPS_DIR}"

echo "Extracted app entries:"
ls -1 "${APPS_DIR}"
echo
echo "Done. Next: ./scripts/export_botsv3.sh --max-events 1000"

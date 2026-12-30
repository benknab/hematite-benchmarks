#!/bin/bash
set -euo pipefail
ip=$(docker inspect "${CORE_CONTAINER:?}" | python3 -c 'import json, os, sys; print(json.load(sys.stdin)[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"])')
  test -n "$ip"
node=$(docker inspect "${CORE_CONTAINER:?}" | python3 -c 'import json, os, sys; print(next(m["Source"] for m in json.load(sys.stdin)[0]["Mounts"] if m["Destination"] == os.environ["CORE_DATADIR"]))')
  test -f "$node/.cookie"
docker run --rm --name "${BENCH_PREFIX:-hematite}-recovery" --network "${CORE_NETWORK:?}" --user "${INDEX_USER:?}" \
    --read-only --tmpfs /tmp --cap-drop=ALL --security-opt=no-new-privileges --oom-score-adj=900 \
    -v "$PWD/../tip26/hematite:/hematite:ro" -v "$PWD/recover.py:/recover.py:ro" \
    -v "$PWD/wallet.py:/wallet.py:ro" -v "$PWD/cases.json:/cases.json:ro" \
    -v "${CORE_BLOCKS:?}:/blocks:ro" -v "$node/.cookie:/node/.cookie:ro" \
    -v "${SSD_MOUNT:?}/hematite-19eb5c7-undo/mainnet:/stock:ro" \
    python:3.13-slim-bookworm python -B /recover.py "$ip:8332"

#!/bin/bash
set -euo pipefail
set -C
umask 077
: "${CORE_CONTAINER:?}" "${CORE_NETWORK:?}" "${LIVE_CONTAINER:?}"
mkdir private
ip=$(docker inspect "$CORE_CONTAINER" | python3 -c 'import json,os,sys; print(json.load(sys.stdin)[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"])')
test -n "$ip"
docker run --rm --network "container:$LIVE_CONTAINER" --read-only --cap-drop=ALL \
  --user "$(id -u):$(id -g)" -v "$PWD/private:/out" -v "$PWD/client.py:/client.py:ro" \
  -v "$PWD/select_wallet.py:/select_wallet.py:ro" \
  python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 \
  python -B /select_wallet.py "$ip" "$@" > selection.jsonl

#!/bin/bash
# Use a fresh directory, unique names, a wallet-disabled node and no peers.
set -euo pipefail
set -C
umask 077
: "${REG_CORE:?}" "${REG_INDEX:?}" "${HEMATITE_BIN:?}" "${CORE_IMAGE:?}"
test "$(id -u)" != 0
test "$REG_CORE" != "$REG_INDEX"
user="$(id -u):$(id -g)"
mkdir core index
core_id=$(docker run -d --name "$REG_CORE" --network none --user "$user" \
  --cap-drop=ALL --security-opt=no-new-privileges -v "$PWD/core:/data" \
  --entrypoint bitcoind "$CORE_IMAGE" -regtest -datadir=/data -listen=0 -connect=0 \
  -dnsseed=0 -disablewallet -rest -server -persistmempool=0 -printtoconsole=1 -debuglogfile=0)
cleanup() {
  if [[ -n ${index_id:-} ]]; then docker stop -t 10 "$index_id"; fi
  docker stop -t 30 "$core_id"
}
trap cleanup EXIT
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$core_id")" = none
docker exec "$core_id" bitcoin-cli -regtest -datadir=/data -rpcwait -rpcwaittimeout=30 \
  generatetodescriptor 110 'raw(a914da1745e9b549bd0bfa1a569971c77eba30cd5a4b87)' > initial.json
index_id=$(docker run -d --name "$REG_INDEX" --network "container:$core_id" \
  --read-only --cap-drop=ALL --security-opt=no-new-privileges --user "$user" \
  -v "$PWD/core:/node:ro" -v "$PWD/index:/db" -v "$HEMATITE_BIN:/hematite:ro" \
  debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c \
  /hematite --spenttxouts --network regtest --db-dir /db --daemon-dir /node \
  --blocks-dir /node/regtest/blocks --daemon-rpc-addr 127.0.0.1:18443)
python_image=python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
docker run --rm --network "container:$core_id" --read-only --cap-drop=ALL --user "$user" \
  "$python_image" python -c '
import time, urllib.request
until = time.monotonic()+60
while time.monotonic()<until:
    try:
        with urllib.request.urlopen("http://127.0.0.1:3002/blocks/tip/height",timeout=3) as r:
            if int(r.read()) == 110:
                break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("regtest server did not reach 110")'
docker run --rm --network "container:$core_id" --read-only --cap-drop=ALL --user "$user" \
  -v "$PWD/core/regtest/.cookie:/cookie:ro" -v "$PWD/client.py:/client.py:ro" \
  -v "$PWD/payment.py:/payment.py:ro" "$python_image" python -B /payment.py > payments.jsonl

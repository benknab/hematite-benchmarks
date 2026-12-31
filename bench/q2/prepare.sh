#!/bin/bash
# Run in an empty private lab directory with the Q2 scripts copied here.
set -euo pipefail
set -C
umask 077
user="$(id -u):$(id -g)"
python_image=python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
image=debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
: "${CORE_IMAGE:?}" "${REG_CORE:?}" "${REG_INDEX:?}" "${LIVE_CONTAINER:?}"
: "${MAIN_INDEX:?}" "${MAIN_CASES:?}" "${CORE_CONTAINER:?}" "${CORE_NETWORK:?}"
: "${HEMATITE_BIN:?}"
test "$(id -u)" != 0
test ! -e core
test ! -e index
test "$(sha256sum "$HEMATITE_BIN" | cut -d' ' -f1)" = "$(docker exec "$LIVE_CONTAINER" sha256sum /hematite | cut -d' ' -f1)"
gcc -O3 -std=c11 -Wall -Wextra -Werror -pthread -static load.c -o load
chmod 755 load
bash core.sh
docker exec "$REG_CORE" bitcoin-cli -regtest -datadir=/data -rpcwait -rpcwaittimeout=60 getblockcount
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$REG_CORE")" = none
docker run --rm --network "container:$REG_CORE" --user "$user" --read-only --cap-drop=ALL \
  -v "$PWD/core/regtest/.cookie:/cookie:ro" -v "$PWD/generate.py:/generate.py:ro" \
  "$python_image" python -B /generate.py > generation.jsonl
docker run -d --name "$REG_INDEX" --network "container:$REG_CORE" --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --user "$user" -v "$PWD/core:/node:ro" \
  -v "$PWD/index:/db" -v "$HEMATITE_BIN:/hematite:ro" "$image" /hematite \
  --spenttxouts --network regtest --db-dir /db --daemon-dir /node \
  --blocks-dir /node/regtest/blocks --daemon-rpc-addr 127.0.0.1:18443
docker run --rm --network "container:$REG_INDEX" --read-only --cap-drop=ALL --user "$user" \
  "$python_image" python -c '
import time, urllib.request
deadline = time.monotonic()+120
while time.monotonic()<deadline:
    try:
        with urllib.request.urlopen("http://127.0.0.1:3002/blocks/tip/height",timeout=3) as r:
            if int(r.read()) == 1500:
                break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit("regtest server did not reach 1500")'
ip=$(docker inspect "$CORE_CONTAINER" | python3 -c 'import json,os,sys; print(json.load(sys.stdin)[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"])')
test -n "$ip"
for chain in regtest mainnet; do
  mkdir "$chain"
  if [[ $chain == regtest ]]; then
    target=$REG_INDEX
    root=index/regtest
    host=127.0.0.1
    mounts=()
  else
    target=$LIVE_CONTAINER
    root=$MAIN_INDEX
    host=$ip
    mounts=(-v "$MAIN_CASES:/scripts:ro")
  fi
  python3 select_cases.py "$root" > "$chain.cases"
  docker run --rm --network "container:$target" --user "$user" --read-only --cap-drop=ALL \
    -v "$PWD/$chain:/out" -v "$PWD/$chain.cases:/cases:ro" -v "$PWD/fixtures.py:/fixtures.py:ro" \
    "${mounts[@]}" "$python_image" python -B /fixtures.py "$chain" "$host" > "$chain.jsonl"
done

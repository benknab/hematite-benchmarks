#!/bin/bash
set -euo pipefail
mkdir -p core index
docker run -d --name "${REG_CORE:?}" --network none --user "$(id -u):$(id -g)" \
  --cap-drop=ALL --security-opt=no-new-privileges -v "$PWD/core:/data" \
  --entrypoint bitcoind "${CORE_IMAGE:?}" -regtest -datadir=/data -listen=0 \
  -connect=0 -dnsseed=0 -disablewallet -rest -server -persistmempool=0 \
  -printtoconsole=1 -debuglogfile=0 -mocktime=1798600000

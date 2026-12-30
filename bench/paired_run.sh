#!/bin/bash
set -euo pipefail
ip=$(docker inspect "${CORE_CONTAINER:?}" | python3 -c 'import json, os, sys; print(json.load(sys.stdin)[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"])')
  test -n "$ip"
for trial in warmup 1 2 3 4; do
    order="optimized stock"
    if [[ $trial = 1 || $trial = 3 ]]; then order="stock optimized"; fi
    for tree in $order; do
        for id in 618 617 619; do
            override=()
            if [ "$id" != 619 ]; then
                override=(-v "$PWD/../replay26/manifest$id:/stock/manifest:ro")
            fi
            echo "$trial $tree $id"
            docker run --rm --network "${CORE_NETWORK:?}" --user "${INDEX_USER:?}" --read-only \
                --cap-drop=ALL --security-opt=no-new-privileges --oom-score-adj=900 \
                -v "$PWD/$tree/hematite:/hematite:ro" \
                -v "${CORE_BLOCKS:?}:/blocks:ro" \
                -v "${STOCK_INDEX:?}:/stock:ro" \
                "${override[@]}" debian:bookworm-slim /hematite "$ip:8332"
        done
    done
done

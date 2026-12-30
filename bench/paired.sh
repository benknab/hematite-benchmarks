#!/bin/bash
# Run in phase1 with pristine stock and optimized source trees and replay.blood.in.
set -euo pipefail
for tree in stock optimized; do
    sed -i '/^pub fn main()/,$d' "$tree/src/main.blood"
    sed '/batch.undo.clear()/,/legacy_build_ns=/d' replay.blood.in > "$tree/src/paired.blood"
    if [ "$tree" = stock ]; then
        sed -i '/batch.fetch_undo/d' "$tree/src/paired.blood"
    fi
    docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
        -v "$PWD/../tool26:/tool:ro" -v "$PWD/$tree:/work" -w /work \
        "${BUILD_IMAGE:?}" sh -ec '/tool/blood check && /tool/blood test && /tool/blood build' > "$tree.build.log" 2>&1
done

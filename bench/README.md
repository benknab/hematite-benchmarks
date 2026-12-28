# Mainnet benchmark: phase 1

Can the stock `d5e72d0c5d4a65fa2508882b2fcfe0aa461cfda3` binary build a
mainnet index in a 2 GiB cgroup with no swap while other services stay healthy?
This first run measures a shared host with explicit disk limits. It cannot
establish unrestricted throughput or the minimum memory needed for serving.

## What to look for

- `node_files.blood` scans file headers before publishing its first segment.
  Expect HDD reads with no manifest initially. Check read operations and bytes
  separately: the IOPS cap can bind well before the bandwidth cap.
- `sync.blood` publishes batches and `store.blood` merges immutable segments.
  Expect plateaus in transaction count while SSD writes continue and a drop
  in segment count after large merges. Verify with traces before assigning
  causes. A flat count alone cannot identify a merge.
- If anonymous memory grows with the index until the kernel kills the import,
  preserve the last samples, container exit state and kernel counters. A cap
  reached by reclaimable file pages alone does not establish a memory failure.
- Record the first sampled height crossing each checkpoint. Compare changes in
  transaction count per second, active segment bytes per transaction and SSD
  bytes written per active byte. The sample interval can miss transient peaks.
  Shared page cache and kernel writeback can change I/O attribution.

## Reproduce on the benchmark host

This operator script assumes the specific Linux cgroup v2 host layout in
`import.py`. Review device names, network, UID, container names, free space,
mount UUIDs and the empty destination first. Use a fresh directory per run.
Never reuse the systemd or container name while another run owns it.

1. Extract `git archive d5e72d0` into `baseline/`. Verify the Blood 0.0.23
   Linux x86_64 archive against SHA-256
   `22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a`.
   Extract into `tool/`. Build in a separate Debian bookworm-slim container
   with clang-16, lld-16 and libc6-dev, clang and ld.lld on PATH, network
   disabled, two CPUs, 2 GiB RAM and no swap. From the baseline directory run
   `blood check`, `blood test`, `blood build`. Keep the test log.
2. Provide an empty index directory owned by `$INDEX_USER`, mode 755 on the SSD.
   The monitor needs read access to manifest and segment headers. Only mount
   Core's blocks and cookie read-only. The cookie grants RPC access; use
   trusted code only. Core restart replaces the cookie and invalidates the
   bind mount. No benchmark listener is published.
3. Copy the two Python scripts beside `baseline/`. Set `SSD_UUID` and
   `HDD_UUID` to the independently verified mount identifiers. Start with:

```sh
systemd-run --user --unit=hematite-bench --working-directory="$PWD" \
  --setenv=SSD_UUID="$SSD_UUID" --setenv=HDD_UUID="$HDD_UUID" \
  --setenv=SSD_MOUNT --setenv=HDD_MOUNT --setenv=CORE_BLOCKS --setenv=INDEX_USER \
  --setenv=CORE_CONTAINER --setenv=CORE_DATADIR --setenv=CORE_NETWORK \
  --setenv=WATCH_CONTAINERS --setenv=IMPORT_CONTAINER \
  -p "ExecStopPost=/usr/bin/docker stop -t 20 ${IMPORT_CONTAINER:?}" \
  -p RuntimeMaxSec=7d -p MemoryMax=128M -p CPUQuota=20% \
  /usr/bin/python3 -u "$PWD/import.py"
```

Inspect `journalctl --user -u hematite-bench`, `docker logs "$IMPORT_CONTAINER"`
and `python3 report.py run-<timestamp>`. Stop with
`systemctl --user stop hematite-bench`. No automatic restart. Preserve the
stopped container and raw run directory privately; metadata includes local
paths and network details. Each run ends at the first sampled match with
Core height or a stop condition. Check the block hash independently before
claiming correctness. Matching heights alone cannot establish that.

To resume, archive the stopped container under a different name first.
Append `--resume run-<previous timestamp>` to the Python command above.
The supervisor checks the binary digest, segment sizes, contiguous block and
transaction ranges and each segment's final header against Core. It records
the starting checkpoint in a separate run. Allow up to 24 hours for discovery
before the first height increase and one hour between advances thereafter.
Report repeated discovery separately from uninterrupted indexing.

The supervisor records samples every ten seconds. It stops immediately below
12 GiB available memory, 500 GiB free SSD or 100 GiB free root space.
Full memory stalls must exceed 10% on the host or 5% in an individual
monitored service for two minutes. Full I/O stalls must exceed 30% in one
monitored service for three minutes. Each timer resets when its own reading
recovers. Host I/O pressure includes Hematite waiting on its own limits.

## After indexing

Verify transaction bytes, block hashes and proofs against Core before load
testing. Reconstruct [Casa's sample](https://blog.casa.io/electrum-server-performance-report-2022/)
and [Libbitcoin's history groups](https://libbitcoin.org/interface-performance.html)
with a fixed tip and seed. Measure the first pass and repeats separately.
Keep the [Sparrow subscription and refresh phases](https://sparrowwallet.com/docs/server-performance.html)
separate. Test 100 then 1,000 sessions privately, with an ordinary wallet
measuring latency throughout. Compare matched workloads at approved memory
limits. Stop on correctness errors or service impact. Never flush host caches.
Run sustained loads only after validating those limits.

# Mainnet benchmark: Core spent outputs

The original measured candidate uses `19eb5c76ea57f66193f01e0928da10f1280f700c` on top of
upstream `efa1567`. `--spenttxouts` requires a trusted local Bitcoin Core
with REST enabled and undo data available. Keep REST private. The endpoint
is unauthenticated, and block headers do not authenticate the undo values.
The first batch resolves all inputs locally. Later direct batches fetch
`/rest/spenttxouts/<blockhash>.bin` for each nontrivial block. Normal RPC
import at the tip still uses the original builder in that revision. Subsequent
builds also fetch undo for RPC batches. To test those builds, run
`bench/tip_smoke.py` as described in its docstring against a completed,
read-only index. It replays the copied tail in temporary storage and checks
raw blocks and transaction ranges. Report this separately from a fresh sync.
Compare the time to the
same heights and the time between heights 300,000 and 364,000. Include
merges. Record CPU and I/O by Core separately where possible: Core now
reads the undo files outside Hematite's cgroup.

## Stock reference

Run `run-20261229T091511Z` started with an empty index at 09:15:11 UTC
using stock `d5e72d0c5d4a65fa2508882b2fcfe0aa461cfda3` and Core at
height 982140. Include block discovery in elapsed time. The shared host
may have cached block data. No CPU, RAM, swap or device throttles were
configured. The host initially supplied a default 71719-task ceiling
despite Docker's `--pids-limit=-1`; it was cleared during discovery.
Use the recorded cgroup settings to verify effective limits.

## What to look for

- `node_files.blood` scans file headers before publishing its first segment.
  Expect HDD reads with no manifest initially. Check read operations and bytes
   separately to distinguish small reads from sequential throughput.
- `sync.blood` publishes batches and `store.blood` merges immutable segments.
  Expect plateaus in transaction count while SSD writes continue and a drop
  in segment count after large merges. Verify with traces before assigning
  causes. A flat count alone cannot identify a merge.
- If anonymous memory grows with the index until the kernel kills the import,
   preserve the last samples, container exit state and kernel counters.
- Record the first sampled height crossing each checkpoint. Compare changes in
  transaction count per second, active segment bytes per transaction and SSD
  bytes written per active byte. The sample interval can miss transient peaks.
  Shared page cache and kernel writeback can change I/O attribution.

## Host settings

Use a private Linux host with Docker, cgroup v2, pressure counters and
Python 3.13. Export the variables needed by the selected script in its
launch environment. The scripts do not automatically read `.env`.
Keep local values, credentials, Docker inspection output and raw logs
outside the repository.

- `LAB_ROOT` denotes the directory used in these instructions. Run scripts
  from the specified subdirectory; their input paths are relative to it.
- `CORE_CONTAINER` is the Docker name of a trusted archival Core node.
  `CORE_NETWORK` is its private Docker network, `CORE_DATADIR` the absolute
  data directory mounted inside that container, and `CORE_BLOCKS` the
  absolute host path to the blocks directory. Only the cookie file is
  passed to the indexer, mounted read-only. Never put its value in Git.
- `SSD_MOUNT` and `HDD_MOUNT` are the index and block storage mount points.
  Verify `SSD_UUID` and `HDD_UUID` independently. `INDEX_USER` is the
  non-root numeric UID:GID allowed to read Core's cookie and blocks and
  write the disposable index. Build and scan clients use the invoking UID:GID.
- `IMPORT_CONTAINER` and `LIVE_CONTAINER` name the import and resumed
  server. `BENCH_PREFIX` defaults to `hematite` for disposable clients;
  use the same prefix for the notification client and the gate. Use
  unique names. Set `WATCH_CONTAINERS` to a space-separated list of other
  containers to monitor. Explicitly export an empty string on an isolated
  machine without peers. Core and the relevant live server are checked
  separately. `ELECTRS_CONTAINER` is used by the historical two-server tools.
- For analysis of raw counters, `SSD_MAJ_MIN` and `HDD_MAJ_MIN` identify
  devices in the recorded cgroup `io.stat` using `major:minor` notation.
- For the [paired replay](PHASE1.md), set `BUILD_IMAGE` to a local build
  image with Clang 16 and LLD 16 and `STOCK_INDEX` to the absolute path
  of the read-only stock `mainnet` directory.

## Reproduce on the benchmark host

Before starting `import.py`, review devices, network, UID, container names, free space,
mount UUIDs and the empty destination first. Use a fresh directory per run.
Never reuse the systemd or container name while another run owns it.

1. Extract `git archive 19eb5c7` into `sync26/`. Verify the Blood 0.0.26
   Linux x86_64 archive against SHA-256
   `48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6`.
   Extract into `tool26/`. Build in a separate Debian bookworm-slim container
   with clang-16, lld-16 and libc6-dev, clang and ld.lld on PATH, network
   disabled. From the candidate directory run
   `blood check`, `blood test`, `blood build`. Keep the test log.
   Run `bench/smoke.py` with Python 3.13 in a disposable container as Core's
   user, with writable temporary storage, the built binary at `/hematite`
   and Core's block directory at `/blocks` (both read-only). Pass Core's
   private REST `IP:port` as the sole argument. The test simulates a shorter
   RPC chain and forwards the binary's actual REST requests to Core. Exclude
   `run-20261229T145949Z`: build `4f12b39` ignored the flag during import.
2. Provide an empty `$SSD_MOUNT/hematite-19eb5c7-undo` owned by `$INDEX_USER`, mode 755.
   The monitor needs read access to manifest and segment headers. Only mount
   Core's blocks and cookie read-only. The cookie grants RPC access; use
   trusted code only. Core restart replaces the cookie and invalidates the
   bind mount. No benchmark listener is published.
3. Copy the Python scripts beside `sync26/`. Set `SSD_UUID` and
   `HDD_UUID` to the independently verified mount identifiers. Start with:

```sh
systemd-run --user --unit=hematite-bench --working-directory="$PWD" \
  --setenv=SSD_UUID="$SSD_UUID" --setenv=HDD_UUID="$HDD_UUID" \
  --setenv=SSD_MOUNT --setenv=HDD_MOUNT --setenv=CORE_BLOCKS --setenv=INDEX_USER \
  --setenv=CORE_CONTAINER --setenv=CORE_DATADIR --setenv=CORE_NETWORK \
  --setenv=IMPORT_CONTAINER \
  -p "ExecStopPost=/usr/bin/docker stop -t 20 ${IMPORT_CONTAINER:?}" \
  /usr/bin/python3 -u "$PWD/import.py"
```

Inspect `journalctl --user -u hematite-bench`, `docker logs "$IMPORT_CONTAINER"`
and `python3 report.py run-<timestamp>`. Stop with
`systemctl --user stop hematite-bench`. No automatic restart. Preserve the
stopped container and raw run directory privately; metadata includes
hardware details and local paths. A sampled Core height match starts `probe.py`.
It checks the corresponding block hash after the listeners start, then times
64 seeded random block heights and one random transaction per block over
Electrum and Esplora. Core supplies expected values and may warm disk pages.
These are sequential loopback calls, one initial and three repeat passes,
alternating protocol order. Times include client parsing. Only a verified
1,024 responses produce `queries-complete.json`. Inspect `probe.log`,
`cases.json` and `queries.jsonl` for results. The supervisor stops Hematite
when the probe exits.

To resume, archive the stopped container under a different name first.
Append `--resume run-<previous timestamp>` to the Python command above.
The supervisor checks the binary digest, segment sizes, contiguous block and
transaction ranges and each segment's final header against Core. It records
the starting checkpoint in a separate run. Header discovery and merges
can leave height unchanged while device counters advance.
Report repeated discovery separately from uninterrupted indexing.

The supervisor records samples every ten seconds. Pressure, available memory
and disk space are informational. The OOM score adjustment makes Hematite a
preferred victim if the host runs out of memory.

## Read-only replay

In a disposable copy of the candidate source, replace the final `pub fn main()`
in `src/main.blood` with the entry point in `bench/replay.blood.in` (copy
that file to `src/replay.blood` and remove the old main function). Build and
run with Core's private `IP:port` as the sole argument, mounting the paused
stock `mainnet` directory at `/stock` and Core block directory at `/blocks`,
both read-only. The last direct segment is rebuilt against the preceding
index and compared byte for byte with stock and the legacy builder. Use
a separate read-only manifest overlay ending at an earlier segment to
repeat. Cache state affects both timings; these exclude discovery, writes,
merging and serving.

## After indexing

Verify transaction bytes, block hashes and proofs against Core before load
testing. Reconstruct [Casa's sample](https://blog.casa.io/electrum-server-performance-report-2022/)
and [Libbitcoin's history groups](https://libbitcoin.org/interface-performance.html)
with a fixed tip and seed. Measure the first pass and repeats separately.
Keep the [Sparrow subscription and refresh phases](https://sparrowwallet.com/docs/server-performance.html)
separate. Test 100 then 1,000 sessions privately, with an ordinary wallet
measuring latency throughout. Compare matched workloads. Stop on correctness
errors or service failure. Never flush host caches.
Run sustained loads only after validating those limits.

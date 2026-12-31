# Mainnet measurements

The local `results/` snapshot contains compressed JSON and JSONL, trial logs
and SHA-256 checksums. Verify from that directory with `shasum -a 256 -c SHA256SUMS`.
Times are UTC. The 2026-12-31 10:12 export replaces the interim snapshot
from the first archive commit. Only the ongoing live server telemetry is marked `partial`.
The two failed sequential attempts under `rejected-limit`
and `stale-tip` are diagnostic records only.

- `run-20261229T091511Z`: uncapped stock d5e72d0, Blood 0.0.23, stopped early.
- `run-20261229T161740Z`: full sync 19eb5c7, Blood 0.0.26, historical spent
  outputs and legacy RPC tail.
- `live-20261229T230536Z`: 8203082 resumed from the completed index, with
  RPC spent outputs. See [wallet protocol](LIVE.md).
- `phase1`: [publication trials](PHASE1.md), including the paired builder
  comparison, raw notification arrivals, recovery trials and query timings.
  The completed soak files are `hematite-soak-100.jsonl.gz` and
  `hematite-soak-100.stats.gz`.

## 24-hour stability run

The client connected on 2026-12-30 at 09:57:18.693 and recorded completion
on 2026-12-31 at 09:57:37.467 (86,418.77 seconds). The service exited
successfully. All 1,438 consecutive rounds contained 100 clients with 12
checked reads each: 1,725,600 reads. The server had 8,582 resource samples
and no recorded out-of-memory kills.

The raw log contains 13,697 header notifications spanning all 137 heights
982,290–982,426. Heights 982,295, 982,305 and 982,369 each have 99 records;
the rest have 100. The soak log lacks listener IDs, so it cannot establish
per-client delivery or explain those three shortfalls. This is separate
from the dedicated ten-block notification test. The export removes
notification parameters; the height counts come from the original host log.

The [electrs comparison](COMPARISON.md) overlapped on December 30 from
12:05:18 to 13:05:15. Nearest-rank soak p99 was 19.55 ms during that window versus
2.98 ms in the preceding window (70,800 reads each, excluding boundary
rounds). The earlier comparison note reports 19.56 ms, the next observation
in the sorted sample. Other work shared the host; the overlap does not establish cause.
The [mempool sample](FRESHNESS.md) also overlapped at 16:09:32–16:18:11.

The unmodified source files remain on the benchmark host. From the lab
root, `python3 archive.py <new-directory>` creates a new export. It omits
host configuration, notification parameters and most process details.
Review exports before any external publication.

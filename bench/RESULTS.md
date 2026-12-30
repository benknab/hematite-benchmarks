# Mainnet measurements

The local `results/` snapshot contains compressed JSON and JSONL, trial logs
and SHA-256 checksums. Verify from that directory with `shasum -a 256 -c SHA256SUMS`.
Times are UTC. The snapshot was taken on 2026-12-30 during the stability
run. Files marked `partial` are incomplete. Keep them separate from a
completed run. The two failed sequential attempts under `rejected-limit`
and `stale-tip` are diagnostic records only.

- `run-20261229T091511Z`: uncapped stock d5e72d0, Blood 0.0.23, stopped early.
- `run-20261229T161740Z`: full sync 19eb5c7, Blood 0.0.26, historical spent
  outputs and legacy RPC tail.
- `live-20261229T230536Z`: 8203082 resumed from the completed index, with
  RPC spent outputs. See [wallet protocol](LIVE.md).
- `phase1`: [publication trials](PHASE1.md), including the paired builder
  comparison, raw notification arrivals, recovery trials and query timings.
  The 24-hour client started 2026-12-30 09:57 UTC.

The unmodified source files remain on the benchmark host. From the lab
root, `python3 archive.py <new-directory>` creates a new export. It omits
host configuration, notification parameters and most process details.
Review exports before any external publication.

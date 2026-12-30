# Mainnet publication trials

Run on the private Linux host from `$LAB_ROOT/phase1`, with `probe.py`
and `run_wallet.py` in the parent and `wallet.py` alongside the scripts.
Use normal Python with assertions enabled. Retain all artifacts, including
failed attempts, under distinct names. The host has active neighboring
services. Do not evict caches. No throughput ranking or cold-cache claim.

## Plan and gates

- Compare the d5e72d0 and 8203082 segment builders on the same immutable
  835 blocks. Expect fewer historical reads to help first access and REST
  overhead to matter on repeat. Require every byte to match stock. Extract
  `src`, `package.blood`, `package.lock` from the commits into `stock/` and
  `optimized/`. Copy `replay.blood.in`, run `bash paired.sh`, then
  `bash paired_run.sh > paired.log 2>&1`. Use Blood 0.0.26 and Clang 16
  for both. One warm-up pair then four alternating pairs. Report read,
  REST and build times separately; exclude Docker and compiler startup.
- Run `notify.py 1000` in a private Python container sharing the live
  network namespace. Keep its JSONL stdout in `notify.jsonl`. Each client
  subscribes to headers and 20 shared empty scripts. `python3 notify_report.py`
  joins ten consecutive headers by hash to Core UpdateTip and by height to
  Hematite batch logs. Docker log timestamps approximate acceptance and
  publication. Client timestamps include Python scheduling. This measures
  header fan-out; script activity needs a separate workload.
- `python3 canonical.py` samples 1,000 distinct heights with one transaction
  each, weighted equally by height. Query headers and proofs at the first
  500 heights. Select script strata in seeded order from the earlier
  classification. Core independently supplies transaction bytes and funding
  events. Historical balance and UTXO totals are internal cross-checks.
  Keep the 500-entry server defaults and count expected limit replies.
- Run `python3 peaks.py > peaks.json` against the immutable reference.
  Reconstruct each UTXO set, checking spent outpoints and amounts. Within
  each block apply outputs before inputs for the historical 500-coin limit.
  Run `python3 delta.py` to check later Core funding and spends of new
  outputs. It cannot track spends of older coins; if totals disagree,
  stop and investigate rather than changing the expected response.
  Archive `current.json` with the run. Make `current.json`, `peaks.json`,
  `phase.py` and `wallet.py` readable to the isolated
  unprivileged client. Run `python3 run_phase.py sequential` before
  `python3 run_phase.py 10 50 200 1000 2000`. Require zero unexpected
  errors, no service failures and no OOM kills. Investigate changed chain
  or mempool data before repeating. The first pass is separate from three
  repeats. Each mixed client subscribes to headers and 20 scripts from the
  1,200-key non-heavy pool, then issues 24 sequential calls per round.
  The separate 1,000 notification listeners add idle connections. Trials
  reuse sockets. This measures short closed-loop bursts with client overhead.
  Expect throughput to flatten and tail latency to rise. Report wall time,
  call distributions and sampled server resources with `phase_report.py`
  on the completed JSONL paths. Serial service rates exclude client work.
  Repeat 200, 1,000 and 2,000 with `python3 run_phase.py sharded` to
  check client saturation. Four processes synchronize before each round,
  using the same seeds, clients and subscriptions. Count from earliest
  start to latest finish. The single-process and four-process tests run
  in that order; cache warming may contribute to differences.
- Copy `cases.json` from run-20261229T161740Z, then `bash recover.sh`.
  Three disposable tmpfs trials each kill the catch-up child after a
  published batch, terminate the serving child, and kill the serving child.
  Verify Core tip identity at the served height and 64 transaction digests
  on each restart. No live daemon is signalled. These are process crashes,
  not power loss, mid-write fault injection or a fresh genesis import.

After the replay, recovery and load commands finish, run `python3 gate.py`
in a user systemd unit. This checks the artifacts and waits for the
notification container to finish, then starts the 24-hour soak only
after the header measurements pass. Hold 100 clients and 2,000 subscriptions with a mixed
read per client every five seconds plus response time. Track latency,
disconnects, RSS, anonymous pages, descriptors and live tip progress.
Compare early and late windows, accounting for blocks and merges.

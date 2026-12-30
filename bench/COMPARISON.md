# Same-host Electrum comparison

The existing electrs 0.12.1 and Hematite 8203082 deployments serve one
additional, read-only client at a time. Both use the same Bitcoin Core node
and HDD. Electrs has a 4 GiB memory limit and an eight-CPU quota, with its
index on the host's NVMe root volume. Hematite runs uncapped on a separate
NVMe drive and continues its 100-client stability workload throughout.
Record the comparison window in that workload's analysis. Electrs may
also have ordinary wallet traffic. These numbers characterize the running
deployments. They cannot isolate the effect of implementation alone.

Run on the measurement host in a new directory beside `phase1`, with `probe.py`
and `run_wallet.py` in the parent. Copy `phase1/current.json`, `wallet.py`,
`compare.py`, `run_compare.py` and `compare_report.py` into it. The first
three must be readable by the unprivileged client. Run with assertions
enabled. `python3 run_compare.py` uses the pinned Python image and shares
each target's network namespace without publishing a port. It stops on
unexpected responses, mismatches, service failures or restarts. Preserve
any incomplete trials separately.

Each pass negotiates Electrum 1.4 and checks the subscribed tip against
Core. It then requests 500 headers, 500 proofs and 1,000 transactions from
the phase 1 corpus, followed by 20 empty and 100 normal scripts. Each
script is subscribed before history, balance and UTXO reads. No batching.
The host compares response digests across passes, including exact confirmed
history and UTXO sets. The first pass starts with electrs. Reverse order
each round to reduce order bias. Shared caches remain in place.

`python3 compare_report.py` reports first access and three repeats. Total
elapsed time includes client validation and logging after tip negotiation.
Per-method latency includes response parsing; summed wallet call time
excludes validation between requests. Each repeat statistic is the median
of three per-pass measurements. Do not extrapolate to concurrent throughput,
initial sync, crash recovery or the full 3,000-script wallet.

## 2026-12-30 results

`comparison-1204/` contains the eight verified passes, resource snapshots,
summary and two follow-up ping logs. The input is `results/phase1/current.json.gz`
after decompression. All 19,840 timed responses agreed. The comparison ran
12:05:18–13:05:15 UTC. Live tips advanced from 982302 to 982308.

First-pass elapsed time for 2,480 calls was 913.63 s for electrs and
9.16 s for Hematite. Median repeat elapsed was 888.44 s and 0.235 s
respectively. The first server can warm shared storage for the second.

A separate `server.ping` check on an established socket sent
1, 1, 1, 10 and 20 calls per round trip with TCP_NODELAY off, then on.
Even single pings took 335–461 ms on electrs, while 20-call batches took
340–347 ms total.

At 14:07 UTC, `electrs_delay.py` sampled the deployment's Prometheus
counters around each ping on one connection. See `comparison-1204/delay.jsonl`.
Median response time after a 0/150/800 ms client pause was 342.73/193.86/0.142 ms.
Sync completions during those requests were 20/20, 10/10 and 0/10.
The 20 immediate requests took 7.14 s; completed sync cycles accounted
for 7.17 s including work begun before the requests. Ping handlers
totaled 13.47 microseconds. Counters are process-wide.

The [v0.12.1 loop](https://github.com/romanz/electrs/blob/d0aa1c30b6f5285f01d89ff6c85e8a6046b226ee/src/server.rs#L89-L124)
syncs when the queue drains before accepting more work. This explains
why strictly sequential calls wait. The tracker checks the chain and,
when caught up, refreshes the mempool including a full txid list.
Core had about 170,000 pending transactions. To apportion sync time,
time `index.sync`, `MempoolSyncUpdate::poll` and `apply_sync_update`
on an isolated instrumented build, or trace Core RPC durations if available.
Compare batched and pipelined requests before making throughput claims.

The ongoing Hematite soak's pooled p99 rose from 2.98 ms in the preceding
hour to 19.56 ms during comparison (70,800 calls in each window, excluding
boundary rounds). Overlap alone cannot establish the cause. Separate this
interval from the rest of the stability analysis.

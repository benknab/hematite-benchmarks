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

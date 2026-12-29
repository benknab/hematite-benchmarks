# Live evaluation protocol

Start with 8203082 and a private copy of the 19eb5c7 manifest. Use absolute
links to the original immutable files, mounted read-only at the same path.
Keep that checkpoint until the live run is retired. Run `import.py --live
run-20261229T161740Z` with the same mount checks as the initial import.
Live storage includes referenced bytes. Do not add them to original disk use.
Keep the workload client in a separate container sharing only loopback networking.
No global cache eviction, pressure injection or resource caps. Stop the client
on incorrect results or neighboring service failure. Separate protocol rejections
from data mismatches. Never use private wallet data or broadcast transactions.

Copy the Python scripts together into the experiment root on the measurement host.
Keep `wallet.py` readable by the unprivileged client. In a fresh live output
directory, after checking the tip against Core, run:

```sh
python3 ../corpus.py .
python3 ../run_wallet.py proofs ../run-20261229T161740Z/cases.json
python3 ../run_wallet.py classify
python3 ../run_wallet.py wallet
python3 ../wallet_report.py
python3 ../run_wallet.py subscriptions
```

Each stage creates a new raw file. Keep incomplete files for diagnosis.
The first live run launched proofs and classify directly via `wallet.py`
before the host wrapper was added. Those stages have 10-second supervisor
samples only. Use normal Python with assertions enabled for verification.

## Initial live trials

- Record process RSS, anonymous and file-backed pages, page tables, faults,
  CPU and HDD/SSD counters. A shared file can be charged to another cgroup.
  Predict that file-backed RSS dominates anonymous memory at idle; reject if
  anonymous RSS exceeds file RSS. Test how both change as subscriptions grow.
- Replay the 64 Core reference cases, verify the fixed checkpoint, header
  chains, proofs and transaction digests. First access here may be cached.
  Predict lower median repeat latency for raw transactions; compare by method.
- Sample 4,096 unique funded scripts without replacement from the sorted
  union of positive address outputs at 599900 through 600100 inclusive (seed
  212758), plus 1,024 synthetic empty keys. Record the 10-999 transaction
  stratum separately. This approximates [Casa](https://blog.casa.io/electrum-server-performance-report-2022/);
  later history, script-level deduplication and sample size differ.
  Classify via Esplora once before wallet timing. Use the resulting fixed
  script order for three sequential trials. Treat script statistics as a
  cross-check; Core independently identifies sampled funding transactions.
- [Sparrow](https://sparrowwallet.com/docs/server-performance.html) used about
  3,000 used addresses with batches of 50. Probe 1, 10, 20, 21, 50 and 100
  separately on fresh sockets. `MAX_BATCH` is 20. Report disconnects and
  use supported sizes for adaptations. Time subscription, retrieval of
  histories for used keys, balance and UTXO refresh, and unchanged reconnect.
  One outstanding request per connection. Compare identical script sets.
  Predict lower total time with batching; reject if medians do not improve.
  Record elapsed times including client work; do not infer WAN performance.

## Subsequent gates

The first subscription experiment is a memory diagnostic, separate from
mixed-load capacity. Hold 100 sessions with 200 deterministic empty script
subscriptions each. Compare 200 shared keys to 20,000 distinct keys in
alternating order over three pairs. Keep a separate small reference client
active during setup. Predict higher anonymous memory for distinct keys.
Measure at baseline, after connect, after subscription and after disconnect.
Allocator retention can mask the difference; if samples overlap, repeat
on separate fresh processes before drawing conclusions. Require all null
statuses, matching header subscriptions and successful reference requests.
Record setup and ping latencies. No capacity estimate from this diagnostic.

Before capacity claims, expand the corpus to transaction-weighted, uniform,
recent, older, hot and previously untouched data. Cover history counts 0, 1,
2-10, 11-100, 101-1,000, 1,001-10,000, 10,001-100,000 and larger; stratify
UTXOs independently. Validate selected complete histories independently,
including spends. Use working sets exceeding effective cache before making
storage claims. No minimum RAM estimate from an uncapped run.

Then vary outstanding work and network delays, check notification delivery
through real blocks, mempool changes and missed-block reconnects. Isolate
reorg and failure testing on regtest. Reproduce upstream warm 32-connection
request classes separately. Stage public Electrum at 100/20k, 1k/230k,
2k/500k, 5k/1M and 10k/2M clients/subscriptions, varying unique keys,
churn (250/hour), bursts and background activity with a reference wallet.
Test Esplora separately with scheduled open-loop arrivals, measuring queue
delay, drops, client headroom and saturation. Predeclare stage criteria
before ramping. Only after shorter trials establish safe operating points
run the 72-hour soak. Preserve raw runs, trial variation, confidence intervals,
graphs and limits on attribution in the final report.

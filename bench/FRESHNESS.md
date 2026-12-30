# Mainnet freshness and concurrent reads

Question: when Core first reports a transaction, how soon can a new
Electrum watch see it and how much latency does another read experience?
Hematite's separate workers may keep reads responsive while its adaptive
polling delays discovery. electrs' queue-empty sync may advance the
mempool frequently while delaying the next client request.

On the benchmark host, use a fresh directory with `freshness.py`,
`run_freshness.py`, `fresh_report.py` and pyzmq 27.1.0 installed into
`deps/` with the Python 3.13 slim Bookworm image. Only the passive observer
needs pyzmq. Keep client scripts readable by the unprivileged containers.
Run `python3 run_freshness.py` and then `python3 fresh_report.py > report.json`.
The existing Core publishes raw transactions privately at port 28333.
No wallet keys, transaction broadcasts, network changes or restarts.

One host clock timestamps Core rawtx receipt, client dispatch and responses.
Require `getmempoolentry` success: ZMQ also emits transactions from blocks.
Sample the first eligible output per selected transaction at least three
seconds apart, excluding reused keys within the run. Require positive
P2WPKH or P2TR outputs with zero confirmed history per Hematite Esplora.
This filter adds latency before both subscriptions and can warm Hematite.
The host forwards each event to both clients; dispatch differences are
measured. Use one persistent connection per server with an independent
async balance query once a second on the same connection. Delayed requests
can reduce the number of completed reference reads.

For each paired ID, count the first nonempty subscription response or
notification followed by a history response containing the exact unconfirmed
txid. Report latency to both timestamps. The first clock is a proxy; a
subscription digest does not prove which transaction caused it. Positive
status and a matching history bound the client experience but cannot tell
the precise moment internal state changed. The clocks include dispatch
and parsing. A 30-second notification timeout triggers a diagnostic query;
missing, refused and unverified cases must be disclosed separately.

Use nearest-rank p95, sample medians, and paired differences (Hematite
minus electrs). A seeded 5,000-resample percentile interval is exploratory:
events share synchronization cycles, traffic and cache state. A single
short window cannot establish a general service level. A stronger test
would repeat across mempool sizes, separate idle from active client traffic,
and subscribe before broadcasting on an isolated test network.

The exploratory balance breakdown groups requests by estimated send time
(response log timestamp minus measured duration). Compare reads issued
within one second of each sampled ZMQ event with those issued at least
two seconds later, omitting the middle band. The two clients' phases
differ. The label describes probe activity; other transactions continue
to arrive in both windows. The reference request itself may trigger
electrs synchronization.

`fresh_export.py` replaces transaction IDs with run-local integers and
omits script keys. Run `python3 ../fresh_report.py` from `freshness-data/`
to recalculate the summary from the exported samples.

Two preliminary attempts remain separately on the host. The first found
electrs did not support `get_mempool`. The second included a busy script
and stopped on an electrs subscription timeout; Hematite also refused
the long history. Do not mix those attempts with the zero-history cohort.

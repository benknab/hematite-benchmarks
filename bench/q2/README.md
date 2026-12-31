# Paired mainnet and regtest queries

These are reconstructed workloads. The [upstream README](https://github.com/Psycarlo/hematite/blob/5b65871/README.md#benchmark)
specifies the counts, timings and broad request names. It does not specify
the generator, request bytes, object selection or warm-up. `published.csv`
transcribes its Hematite rates separately. The pinned README measured on
an Apple M4. This experiment measures both networks on the same Linux host.

## What ran

- AMD Ryzen 7 8745HS, 16 logical CPUs, 58.6 GiB RAM. Linux
  6.12.113+deb13-amd64, powersave governor. Production block files on
  HDD and index on NVMe. Regtest uses separate lab storage. Other services
  share the host. No cache eviction, CPU pinning or Hematite resource caps.
- Both instances use `820308248b780511a5a254bf5fd33f5fde167a71`, Blood
  0.0.26 and Clang 16. The running binary and the regtest executable both
  hashed to `f0d939d3e96db65715e25b1394253a71b4c8ba11c614672fc19ad8a27c156980`.
  Same default query limits, `--spenttxouts`, file-backed history and
  loopback clients. Core 32.1 on both sides; Q1 used 31.3.0.
- A new Core with Docker networking disabled, wallet disabled, no peers
  and no published ports generated the test blocks. Only the regtest
  server and clients joined that private network namespace. The live
  node continued following mainnet. Each timed client used its target's
  loopback interfaces and no RPC credentials.
- `generate.py` makes 100 maturity blocks, then 1,400 transaction-heavy
  blocks via Core's regtest `generateblock`. The chain has 2,900,001
  transactions including genesis. Non-coinbase serialization totals
  672,422,753 bytes. Core reported 739,510,140 bytes including undo data.
  Upstream's 672 MB accounting is unspecified. The synthetic chain has a
  long sequence of single-input spends with padded unlocking scripts.
  Its history, address diversity and script costs differ from mainnet.

## Workloads

Each method runs alone. For the 17 repeated lookups, `fixtures.py` uses:

- The one-input transaction nearest 232 bytes in blocks 750 and 600,000,
  respectively (232 and 234 bytes). Block transaction counts are 2,072
  and 1,925. REST block requests fetch the first 25 transactions.
- A P2PKH address with one entry and one unspent output, and a P2SH
  address with 315 entries and 96 unspent outputs. The two busy histories
  have different spending patterns and block locality. REST address
  transactions return one page. Electrum history returns all entries.
- The current tip. For mainnet, refresh the expected height from Core
  before each tip trial. A block change mid-trial invalidates the run.

The six additional workloads use REST transaction JSON or Electrum raw
transaction hex. For each network, the client chooses among 32 objects
with replacement, using a distinct xorshift32 stream per connection.
`select_cases.py` draws heights uniformly, transaction numbers uniformly,
or heights in the final 144 blocks of a frozen snapshot. For the height
samples, `fixtures.py` selects one transaction uniformly in the chosen
block. Mainnet sampling ends at the original immutable checkpoint
982,219; "recent" is relative to that height. Regtest ends at 1,500.
The offset table comes from the index. Core supplies the actual block
contents. These small, repeatedly warmed sets do not measure random
access across the entire mainnet index.

Preflight checks compare raw transactions and block page IDs with Core,
verify Merkle roots, and reconcile address counts, balances, transaction
IDs and unspent outputs with the fixture and across both APIs. The
mainnet address cases come from Q1's index-derived corpus. The load
client compares every body to the preflight response, excluding HTTP
headers. This tests response stability. It cannot detect an error shared
by the preflight fixture and every timed reply.

## Timing and analysis

The C client uses 32 threads, each with a persistent TCP connection and
one outstanding request. Electrum negotiates 1.4 before warm-up. Each
connection reads each object once and makes 32 more warm-up calls. All
threads then start from a common barrier. Rates count only checked replies
completed inside the requested interval. Latency runs from immediately
before send through body validation. Histograms use upper microsecond
bounds, with an overflow bin at 100,000 us and a separate maximum in ns.

The method order is shuffled for each of six rounds. Regtest starts even
rounds, mainnet odd rounds. Each short trial lasts one second. Four
additional 60-second pairs cover the repeated and transaction-uniform
REST and Electrum reads. Each long case has one observation per network.
Three one-second regtest pilot files are excluded. The initial Core
launch printed help and exited before generating blocks; the corrected
command is in `core.sh`.

`summary.csv` reports median rates, observed ranges, median of per-trial
nearest-rank latency percentiles, maximum latency, median client CPU
seconds per requested second, and the smallest thread share. Client CPU
includes the end-of-window drain. Thread imbalance and CPU contention
can affect throughput; this setup measures the whole local client/server
pair. Server CPU and cgroup read deltas include launch, warm-up, drain,
and concurrent work. Device layers may double-count reads.

`pairs.csv` computes `100 * (mainnet / regtest - 1)` within each pair
and reports the median and range. Show percentages only for repeated
methods where the larger mean response is within 10% of the smaller,
plus the fixed-purpose tip request. This is a workload matching rule,
not a statistical test. Leave larger page differences and randomized
populations unpaired in percentage terms. All rates remain visible.

## Reproduction

Use the [host settings](../README.md#host-settings) and Python 3.13 with
assertions enabled. For offline analysis run `summarize.py` in an empty
directory, passing the archived trial JSONL files in chronological order
(gzip supported). No node access is required.

For a fresh experiment, use a private, empty lab directory. Copy this
directory's scripts and C source there. Set `REG_CORE` and `REG_INDEX`
to unused disposable Docker names, `BENCH_PREFIX` to a unique client
prefix, `HEMATITE_BIN` to the verified absolute executable path,
`MAIN_CASES` to the decompressed `results/phase1/current.json.gz`, and
`MAIN_INDEX` to the immutable index directory containing `manifest`.
Set `CORE_IMAGE` to `bitcoin/bitcoin@sha256:4c7b3041e3be2f48ed8422d235067d583f5bc37d157682932a29fa4f437dfec8`.
The running mainnet Core must expose private REST to its indexer's
network namespace. The scripts assume Docker and the same host filesystem.

```sh
bash prepare.sh
python3 run.py > trials.jsonl
python3 summarize.py trials.jsonl
```

`prepare.sh` collects the setup steps used in the lab into a single
script. GCC 14.2.0 built `load.c` with `-O3 -std=c11 -Wall -Wextra
-Werror -pthread -static`. Keep Core data, credentials and binary request
fixtures private. Stop the disposable indexer first, then its isolated
Core after analysis. Preserve incomplete logs. For an interrupted run,
pass the existing trial files to `run.py` and redirect to a new file.
Investigate any mismatches before continuing. Health checks compare
container identity, PID, restart count and health before and after each
trial and at two-second intervals during long trials.

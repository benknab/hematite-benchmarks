# Wallet experiment

Use Python 3.13 on the measurement host. To check the saved measurements
offline, start in the repository root with an empty output directory:

```sh
set -eu
repo=$PWD
data=$repo/bench/q3-data
(cd "$data" && sha256sum -c SHA256SUMS)
python3 bench/q3/check.py "$data"
out=$(mktemp -d)
cd "$out"
python3 "$repo/bench/q3/summarize.py" "$data"
for name in wallets phases payments
do
  cmp "$name.csv" "$data/$name.csv"
done
```

`check.py` independently counts transactions, headers and scripts from the
fixed fixture, checks status hashes, reconciles phase times and recalculates
percentiles. The logs contain timings and counts. Rechecking protocol replies
requires live servers; raw transaction bodies are available from the chain.

## What the synthetic client does

Same [host, binary and storage as Q2](../q2/README.md#what-ran): Core 32.1,
Hematite `8203082`, private loopback, mainnet blocks on HDD, index on NVMe.
Other applications continued running. No cache eviction or Hematite resource
limits. Each Python worker opens its own Electrum 1.4 connection, with one
outstanding request or batch of up to 20. No automatic retries. Timing uses
a monotonic clock and includes JSON, parsing and verification on the client.

1. Prepare keys outside the timer. Connect, negotiate protocol and subscribe
   to headers. Subscribe to two interleaved branches with one unused key per
   ten used keys and 20 unused keys at each end of discovery. The last batch
   ends exactly at the known gap. Compare every status, including nulls.
2. Read histories for used keys, recalculate subscription hashes and deduplicate
   transaction IDs. Download each transaction, parse inputs and outputs,
   strip witness data for the txid check and compare funding bytes against
   Core's digest. The download phase includes this work.
3. Fetch one header per relevant height and match its hash to Core. Request
   and verify a Merkle branch per transaction. Rebuild wallet outputs and
   spends, match the transactions touching each key, compare all balances
   and every reported unspent outpoint, height and amount. Stop the usable
   wallet timer here. This checks inclusion against Core's chain; it does
   not validate a header chain from genesis or prove history completeness.
4. Repeat balance and unspent reads on the same connection. Separately time
   a new connection, handshake, header subscription and rediscovery with
   unchanged statuses. No key derivation, persistent database, signing,
   encryption, remote network or UI work is included.

## Sample

`select_wallet.py` uses seed 2027010301, shuffles non-coinbase transactions
in sampled Core blocks and takes up to 120 unique scripts per block. It
selects the first eligible positive address output per transaction of at
most 4,000 bytes. It keeps 2,500 scripts per range, interleaved in this order:
180000-349999, 350000-599999, 600000-849999 and 980519-982390 inclusive.
The last range is relative to the selection tip, 982535. This samples funding
events, without inferring common ownership.

Only confirmed one- or two-entry histories beginning with that funding
transaction qualify. Of 22,218 screened scripts, 2,935 hit the history limit,
9 had mempool activity and 9,225 failed other history criteria. Of 10,049
eligible scripts, the fixture retains 10,000. See `selection.jsonl` for the
breakdown. Selection itself touches the index. Fresh selection can differ
when a script is spent or reused; replay from `wallet.json.gz` instead for
the original keys. A changed status fails the test.

## Live collection

Copy this directory into fresh storage. Use private Docker settings from
the [operator guide](../README.md#host-settings). Set `LIVE_CONTAINER` to
the private Hematite container, `CORE_CONTAINER` to Core, `CORE_NETWORK`
to its private network, `WATCH_CONTAINERS` to a space-separated list of
neighboring services and `BENCH_PREFIX` to a unique client prefix. The
selector requires private REST on port 8332. The wallet clients receive
only the fixture and code. Use either `bash select.sh 982535` or:

```sh
mkdir -m 700 private
gzip -dc "$data/wallet.json.gz" > private/wallet.json
```

The original order, excluding interrupted runs, was:

```sh
unset PRESSURE_AWARE
python3 run.py pilot
python3 run.py paired 10-1 10-4 100-4 100-1 1000-1
export PRESSURE_AWARE=1
python3 run.py paired 1000-4
python3 update_fixture.py
mv private/wallet.json private/selection.json
mv private/updated.json private/wallet.json
python3 run.py paired 3000-4 3000-1 10000-1 10000-4
python3 run.py mixed
```

The fixture update replays a second receipt at output 0 in block 982539.
Core's block JSON showed a matching script hash at index 9783. The first
3,000-key group caught the changed subscription and was excluded in full.
No earlier fixed-size group used that key. The update script expects the
archived sample; independently drawn samples need their own checks.

`first` was an unsuccessful warm-up. It pauses between batches when Linux
memory full PSI avg10 reaches 1.5%. The supervisor checks available RAM,
pressure, container health, identity and restarts every three seconds.
Originally it stopped the benchmark client at 2% full avg60, 5% full avg10 during
warm-up or 2% full avg10 in timed runs, or at 8 GiB available memory.
The pilot and first two aborted attempts predated the warm-up pause and avg60 check.
After the interrupted four-client run, `PRESSURE_AWARE=1` made clients
pause before each batch while full avg10 was at least 1%, checking once
per second. The supervisor then stopped clients at 8% full avg10 or 4%
full avg60, keeping the RAM and service checks. This allows time for
pressure to fall while clients are idle. All pauses count toward elapsed
times. `wallets.csv` shows affected sessions and total pause times summed
across clients. The pressure check itself costs time even when there is
no pause. Original unpaced clients omitted pause accounting and used
180 s round and 600 s queue timeouts (now 900 and 1,800 s). The scripts
apply no limits to Hematite. Keep separate directories for any retries.

`paired` runs five rounds at each size with one and four processes, alternating
which concurrency goes first by size. Workers synchronize at each round.
Starting offsets are 0, 2500, 5000 and 7500 with wraparound. At 3,000 keys
the samples overlap; at 10,000 they cover the same set. `mixed` starts four
workers together, cycling through sizes at different offsets for 60 seconds
and finishing in-flight work. Run seconds include worker startup and drain,
refresh and reconnect. Each CSV pools individual sessions per size and run.
Medians average the middle pair for even counts; p95 uses nearest rank.
Five solo observations give p95 equal to the maximum.

## Controlled payments

Use a separate fresh directory with `client.py`, `payment.py`, `regtest.sh`,
unique `REG_CORE` and `REG_INDEX` names, `HEMATITE_BIN` set to the absolute
executable path and
`CORE_IMAGE=bitcoin/bitcoin@sha256:4c7b3041e3be2f48ed8422d235067d583f5bc37d157682932a29fa4f437dfec8`.
Run `bash regtest.sh`. This packages the individual Docker steps used for
collection. Core runs with networking and wallet disabled; only the isolated
client receives its regtest cookie. Check for zero peers and empty mempool
before each event. No mainnet spending or broadcasting.

Mine 110 blocks to P2SH wrapping OP_TRUE. Spend one mature coinbase per
event to a fresh synthetic P2WPKH output, after all watchers return null.
Vary the submission phase with seeded delays. Alternate 1, 4, 4, 1 watchers
for 48 events. Time from Core's send response until the client reads a push
and verifies its status, history, balance and transaction. Mine that payment
alone alongside the coinbase and repeat from Core's mining response, adding
header and Merkle verification. Notices can already be buffered at the start.
Use the last listener per event for each statistic. Submission and mining
durations are separate in `payments.jsonl`. The regtest numbers exclude any
wait for a miner and reflect a tiny local mempool.

# Hematite mainnet benchmarks

Measurements, methods and scripts for indexing and serving Bitcoin mainnet
with Hematite. The tests used public blockchain data and synthetic wallets.

## Research questions

1. [Can Hematite index mainnet, stay current and answer correctly?](bench/Q1.md)
   One full import, a 24-hour workload and independent Bitcoin Core checks.
2. [How does the published regtest workload scale to mainnet?](bench/Q2.md)
   284 trials across 17 repeated methods, randomized samples and sustained reads.
3. [What does a wallet experience?](bench/Q3.md)
   Synthetic mainnet restores, refreshes, reconnects and isolated regtest payments.

## Check the data

Each archive has a SHA-256 manifest. These checks run offline on Linux
with Python 3.13:

```sh
set -e
for dataset in results q1-data q2-data q3-data freshness-data comparison-1204
do
  (cd "bench/$dataset" && sha256sum --quiet -c SHA256SUMS)
done
python3 bench/q3/check.py bench/q3-data
```

See [archive provenance](bench/RESULTS.md), [import instructions](bench/README.md),
the [trial protocol](bench/PHASE1.md) and the steps to rebuild the
[query](bench/q2/README.md#reproduction) and [wallet](bench/q3/README.md) summaries.
The [mempool sample](bench/FRESHNESS.md) and [electrs comparison](bench/COMPARISON.md)
cover separate workloads.

## Host configuration

Offline checks need no Docker access or environment settings. The
[operator guide](bench/README.md#host-settings) lists the variables for
live collection. Keep local settings outside Git. Archived filenames use
stable workload labels independent of the container names.

## Source revisions

The measured builds used the `--spenttxouts` change in
[Hematite PR #5](https://github.com/Psycarlo/hematite/pull/5).
Run application `git archive` commands in the Hematite source checkout.

- Fresh historical import: `19eb5c76ea57f66193f01e0928da10f1280f700c`.
- Resumed live service: `820308248b780511a5a254bf5fd33f5fde167a71`.

The benchmark history was extracted separately from the application.
The original MIT notice is retained in [LICENSE](LICENSE).

# Hematite mainnet benchmarks

Measurements and methods for Bitcoin mainnet.

## Research questions

1. [Can Hematite index mainnet, stay current and answer correctly?](bench/Q1.md)
   One full import, a 24-hour workload and independent Bitcoin Core checks.
2. [How does the published regtest workload scale to mainnet?](bench/Q2.md)
   Experimental design. Paired trials are pending.
3. [What does a wallet experience?](bench/LIVE.md)
   Preliminary workloads and [mempool measurements](bench/FRESHNESS.md).

## Check the data

See [archive provenance](bench/RESULTS.md).

## Source revisions

- Fresh historical import: `19eb5c76ea57f66193f01e0928da10f1280f700c`.
- Resumed live service: `820308248b780511a5a254bf5fd33f5fde167a71`.

The benchmark history was extracted separately from the application.
The original MIT notice is retained in [LICENSE](LICENSE).

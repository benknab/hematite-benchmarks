"""Summarize live JSONL results. Run in the measurement directory."""
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean, median


def describe(ns):
    ms = sorted(x / 1e6 for x in ns)
    stats = dict(n=len(ms), mean=mean(ms), median=median(ms), max=max(ms))
    for q in (90, 95, 99, 99.9):
        if len(ms) >= round(100 / (100 - q)):
            stats[f"p{q}"] = ms[math.ceil(q / 100 * len(ms)) - 1]
    return {k: round(v, 4) for k, v in stats.items()}


def report():
    meta = json.loads(Path("wallet.json").read_text())
    assert meta["returncode"] == 0
    timings = defaultdict(list)
    total = defaultdict(list)
    for stage in ("proofs", "classify", "wallet"):
        with open(stage + ".jsonl") as stream:
            for line in stream:
                row = json.loads(line)
                if "elapsed_ns" in row:
                    total[row["used"], row["batch"], row["reconnect"]].append(row["elapsed_ns"])
                elif "method" in row:
                    key = (row["method"], row.get("count", 1), row.get("trial", 0))
                    timings[key].append(row["ns"])
                else:
                    print("protocol", row["batch"], row["outcome"])
    assert len(total) == 24 and all(len(v) == 3 for v in total.values())
    for key, values in sorted(timings.items()):
        print("request_ms", *key, describe(values))
    for (used, batch, reconnect), values in sorted(total.items()):
        print("wallet_ms", used, batch, "reconnect" if reconnect else "refresh",
              round(median(values)/1e6, 2), [round(x/1e6, 2) for x in values])


if __name__ == "__main__":
    report()

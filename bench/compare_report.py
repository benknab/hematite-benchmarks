"""Reconcile and summarize all eight matched passes, keeping first access separate."""
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import median

expected = None
repeats = defaultdict(list)
for trial in range(4):
    for server in ("electrs", "hematite"):
        stem = f"{trial}-{server}"
        rows = list(map(json.loads, Path(stem+".jsonl").read_text().splitlines()))
        assert rows[-1]["complete"]
        calls = [r for r in rows if "method" in r]
        result = {(r["method"], r["case"]): r["digest"] for r in calls}
        assert len(result) == len(calls) == 2480
        if expected is None:
            expected = result
        assert result == expected
        groups = defaultdict(list)
        for r in calls:
            groups[r["method"]].append(r["ns"]/1e6)
            if r["method"] in ("balance", "history", "subscribe", "utxos"):
                groups["wallet"].append(r["ns"]/1e6)
        elapsed = (rows[-1]["time"]-rows[0]["time"])*1000
        summary = dict(server=server, trial=trial, height=rows[0]["height"],
                       start=rows[0]["time"], end=rows[-1]["time"], elapsed_ms=elapsed)
        for name, a in groups.items():
            a.sort()
            summary[name] = dict(count=len(a), p50=median(a), p95=a[math.ceil(.95*len(a))-1],
                                 p99=a[math.ceil(.99*len(a))-1], total_ms=sum(a))
        print(json.dumps(summary))
        if trial:
            repeats[server].append(summary)
for server, trials in repeats.items():
    print(json.dumps(dict(server=server, repeat_median_ms=median(t["elapsed_ms"] for t in trials),
                          methods={name: {metric: median(t[name][metric] for t in trials)
                                   for metric in ("p50", "p95", "p99", "total_ms")}
                                   for name in groups})))

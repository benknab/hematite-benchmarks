"""Summarize wall-clock throughput, client timings and server counters."""
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics
import sys


def latency(ns):
    a = sorted(x/1e6 for x in ns)
    return dict(count=len(a), p50=statistics.median(a), p95=a[math.ceil(.95*len(a))-1],
                p99=a[math.ceil(.99*len(a))-1], maximum=a[-1])


def report(path):
    samples = list(map(json.loads, path.with_suffix(".stats").read_text().splitlines()))
    def metric(row, field):
        return int(next(line.split()[1] for line in row["status"].splitlines()
                        if line.startswith(field+":")))
    print(json.dumps(dict(stage=path.name, samples=len(samples),
          peak_rss_kb=max(metric(r, "VmRSS") for r in samples),
          peak_anon_kb=max(metric(r, "RssAnon") for r in samples),
          peak_fds=max(r["fds"] for r in samples),
          cpu_seconds=(int(samples[-1]["cpu.stat"].split()[1])-
                       int(samples[0]["cpu.stat"].split()[1]))/1e6)))
    groups = defaultdict(list)
    complete = False
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if "results" in row:
                calls = [ns for client in row["results"] for _, ns, _ in client]
                assert len(row["results"]) == row["n"]
                print(json.dumps(dict(n=row["n"], trial=row["trial"], t=row["t"],
                    rps=len(calls)*1e9/row["elapsed"], **latency(calls))))
            elif "outcome" in row:
                groups[row["trial"], row["method"], row["group"], row["outcome"]].append(row["ns"])
            elif "complete" in row:
                complete = True
    assert complete
    if groups:
        assert sum(map(len, groups.values())) == 27000
    for (trial, method, group, outcome), values in groups.items():
        print(json.dumps(dict(method=method, trial=trial, group=group, outcome=outcome,
                              serial_service_rate=len(values)*1e9/sum(values), **latency(values))))


for arg in sys.argv[1:]:
    report(Path(arg))

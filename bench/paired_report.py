"""Verify trial coverage and summarize the three segments together."""
import json
import re
import statistics

trials = {}
with open("paired.log") as stream:
    for line in stream:
        trial, tree, ident = line.split()
        result = next(stream)
        assert result.startswith("identical:"), result
        values = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", result)}
        group = trials.setdefault((trial, tree), {})
        assert ident not in group
        group[ident] = values
assert len(trials) == 10
for tree in ["stock", "optimized"]:
    times = []
    for trial in ["warmup", "1", "2", "3", "4"]:
        segments = trials[trial, tree]
        assert set(segments) == {"617", "618", "619"}
        total = {k: sum(row[k] for row in segments.values())
                 for k in ["blocks", "txs", "read_ns", "undo_ns", "build_ns"]}
        assert total["blocks"] == 835 and total["txs"] == 727958
        seconds = sum(total[k] for k in ("read_ns", "undo_ns", "build_ns"))/1e9
        print(json.dumps(dict(tree=tree, trial=trial, seconds=seconds, **total)))
        if trial != "warmup":
            times.append(seconds)
    print(json.dumps(dict(tree=tree, median=statistics.median(times))))

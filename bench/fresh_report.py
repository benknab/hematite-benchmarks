"""Reconcile samples by ID. Report status delivery separately from verified history."""
from collections import Counter
import json
import math
import random
from statistics import median


def load(name):
    with open(name+".jsonl") as stream:
        return list(map(json.loads, stream))


def stats(a):
    if not a:
        return None
    a = sorted(a)
    return dict(n=len(a), median=median(a), p95=a[math.ceil(.95*len(a))-1], maximum=a[-1])


events = load("core")
cases = {r["case"]: r for r in events if "case" in r}
assert set(cases) == set(range(60))
servers = ["hematite", "electrs"]
raw = {s: load(s) for s in servers}
by_id = {s: {r["case"]: r for r in raw[s] if "case" in r} for s in servers}
for s in servers:
    assert set(by_id[s]) == set(cases)
    assert sum("case" in r for r in raw[s]) == len(cases)
paired = [i for i in cases if cases[i]["confirmed_in_pool"] and
          all("first" in by_id[s][i] for s in servers)]
assert paired
report = dict(start=cases[0]["at"], end=cases[59]["at"], paired=paired,
              core_verified=sum(r["confirmed_in_pool"] for r in cases.values()),
              sequence_gaps=sum(r.get("gap", 0) for r in events),
              screened_out=sum("skipped" in r for r in events),
              unique_transactions=len(set(x["tx"] for x in cases.values())),
              dispatch_skew_ms=stats([abs(by_id[servers[0]][i]["sent"]-by_id[servers[1]][i]["sent"])*1000
                                      for i in paired]))
notified = [i for i in paired if not any(by_id[s][i]["initial"] for s in servers)]
report["both_notified"] = len(notified)
for s in servers:
    rows = by_id[s]
    def times(field):
        return [(rows[i][field]-cases[i]["at"])*1000 for i in paired]
    balances = [(r["t"]-r["balance_ms"]/1000, r["balance_ms"]) for r in raw[s] if "balance_ms" in r]
    gaps = [(min(t-c["at"] for c in cases.values() if t >= c["at"]), ms)
            for t, ms in balances if report["start"] <= t <= report["end"]]
    assert all(cases[i]["at"] <= rows[i]["sent"] <= rows[i]["checked"] for i in paired)
    report[s] = dict(outcomes=Counter("refusal" if "refusal" in r else "timeout" if
        "timeout" in r else "initial" if r["initial"] else "notification" for r in rows.values()),
        dispatch=stats(times("sent")), status=stats(times("first")), verified=stats(times("checked")),
        notice_only=stats([(rows[i]["first"]-cases[i]["at"])*1000 for i in notified]),
        notice_after_ack=stats([(rows[i]["first"]-rows[i]["reply"])*1000 for i in notified]),
        verify_cost=stats([(rows[i]["checked"]-rows[i]["first"])*1000 for i in paired]),
        balance=stats([ms for _, ms in gaps]),
        first_second=stats([ms for gap, ms in gaps if gap < 1]),
        later=stats([ms for gap, ms in gaps if gap >= 2]),
        status_ms=times("first"), history_ms=times("checked"))
for key in ["status_ms", "history_ms"]:
    a, b = [report[s][key] for s in servers]
    diff = [x-y for x, y in zip(a, b)]
    rng = random.Random(212758)
    boots = sorted(median(rng.choices(diff, k=len(diff))) for _ in range(5000))
    report[key] = dict(hematite_first=sum(d < 0 for d in diff), paired_median_difference=median(diff),
                       exploratory_bootstrap=[boots[125], boots[4874]])
print(json.dumps(report, indent=2))

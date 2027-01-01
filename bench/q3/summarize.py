"""Reproduce the wallet and payment distributions using only sanitized timings."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

assert __debug__
root = Path(sys.argv[1])


def records(name):
    with (root/name).open() as f:
        return list(map(json.loads,f))


def pct(xs):
    values = sorted(xs)
    return [round(x,3) for x in (median(values),values[math.ceil(0.95*len(values))-1],max(values))]


def write(name,items):
    with open(name+".csv","x",newline="") as out:
        w = csv.DictWriter(out,fieldnames=items[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(items)


def latency(xs):
    return dict(zip(["p50_ms","p95_ms","max_ms"],pct(xs),strict=True))


payments = records("payments.jsonl")
assert [p["case"] for p in payments]==list(range(48))
pay = []
for n in (1,4):
    group = [p for p in payments if p["clients"]==n]
    assert len(group)==24
    for event in ("incoming","confirmed"):
        assert all(len(p[event])==n and p["height"]==111+p["case"] for p in group)
        for field in ("notice_ms","verified_ms"):
            times = [max(r[field] for r in p[event]) for p in group]
            assert min(times)>=0
            pay.append(dict(listeners=n,events=len(group),event=event,measure=field,**latency(times)))
write("payments",pay)

sizes = [10,100,1000,3000,10000]
files = ["pilot-10-1"]+[f"paired-{size}-{n}" for size in sizes for n in (1,4)]
files.append("sustained-mixed-4")
summary = []
components = []
for label in files:
    *rows,run = records(label+".jsonl")
    clients = run["clients"]
    mode = run["complete"]
    assert all(r["stage"]=="complete" and "error" not in r and r["clients"]==clients for r in rows)
    if mode!="mixed":
        repeats = 5 if label.startswith("paired") else 1
        assert len(rows)==clients*repeats
        assert {(r["worker"],r["trial"]) for r in rows}=={(i,t) for i in range(clients) for t in range(repeats)}
    else:
        assert run["seconds"]>=60 and {r["worker"] for r in rows}==set(range(clients))
        assert {r["size"] for r in rows}==set(sizes)
    for size in sizes if mode=="mixed" else [int(mode)]:
        g = [r for r in rows if r["size"]==size]
        assert all(sum(r["eras"].values())==sum(r["types"].values())==size for r in g)
        assert all(r["requests"]==2+r["watched"]+3*size+2*r["transactions"]+r["headers"] for r in g)
        key = dict(run=label,clients=clients,used=size,sessions=len(g))
        for phase in g[0]["ms"]:
            components.append(dict(**key,phase=phase,**latency([r["ms"][phase] for r in g])))
        summary.append(dict(**key,run_seconds=round(run["seconds"],3),watched=g[0]["watched"],
            pressure_aware=int("usable_pause_ms" in g[0]),
            paused_sessions=sum(any(r.get(k+"_pause_ms",0) for k in ("usable","refresh","reconnect")) for r in g),
            **{k+"_pause_total_ms":round(sum(r.get(k+"_pause_ms",0) for r in g),3)
               for k in ("usable","refresh","reconnect")},
            first_round_median_ms=round(median(r["ms"]["usable"] for r in g if r["trial"]==0),3) if mode!="mixed" else "",
            later_rounds_median_ms=round(median(r["ms"]["usable"] for r in g if r["trial"]>0),3) if label.startswith("paired") else "",
            **{f"median_{k}":median(r[k] for r in g) for k in
               ("entries","transactions","headers","utxos","bytes","raw_bytes","requests")},
            **latency([r["ms"]["usable"] for r in g]),
            **{f"{phase}_{k}":v for phase in ("refresh","reconnect")
               for k,v in latency([r["ms"][phase] for r in g]).items()}))
write("wallets",summary)
write("phases",components)
print("wallet sessions",sum(r["sessions"] for r in summary),"payment listeners",sum(r["clients"] for r in payments))

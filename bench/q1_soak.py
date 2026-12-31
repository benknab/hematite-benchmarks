"""Reconcile local raw soak evidence. Write numeric summaries and public block hashes only."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import os
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import subprocess

assert __debug__
lab = Path("..")
phase = lab/"phase1"


def rows(path):
    with path.open() as stream:
        for line in stream:
            if line.startswith("{"):
                yield json.loads(line)


def pct(values):
    a = sorted(values)
    if not a:
        return dict(n=0)
    return dict(n=len(a), p50=median(a), p95=a[math.ceil(.95*len(a))-1],
                p99=a[math.ceil(.99*len(a))-1], maximum=a[-1])


def save(name, r):
    Path(name+".json").write_text(json.dumps(r, indent=2)+"\n")


def logs(container, args):
    data = subprocess.check_output(["docker","logs","--timestamps",*args,container],
                                   stderr=subprocess.STDOUT,text=True)
    for line in data.splitlines():
        stamp, _, text = line.partition(" ")
        if stamp.endswith("Z"):
            yield datetime.fromisoformat(stamp[:-1]+"+00:00").timestamp(), text


def utc(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat()


assert len(list(rows(phase/"paired_report.jsonl"))) == 12
assert (phase/"paired.log").read_text().count("identical:") == 30
assert sum(r["verified"] for r in rows(phase/"recovery.log")) == 576
assert sum(r["clients"] for r in rows(phase/"notify_report.jsonl")) == 10000
assert sum(r["count"] for r in rows(phase/"phase_report.jsonl") if "outcome" in r) == 27000

rounds = []
notices = defaultdict(list)
methods = Counter()
start = end = None
for r in rows(phase/"hematite-soak-100.jsonl"):
    assert end is None
    if "connected" in r:
        assert start is None and r["connected"] == 100
        start = r["t"]
    elif "notification" in r:
        assert r["notification"] == "blockchain.headers.subscribe"
        tip = r["params"][0]
        raw = bytes.fromhex(tip["hex"])
        assert len(raw) == 80
        bh = hashlib.sha256(hashlib.sha256(raw).digest()).digest()[::-1].hex()
        notices[tip["height"]].append((r["t"],bh))
    elif "results" in r:
        assert len(rounds) == r["trial"] and len(r["results"]) == r["n"] == 100
        assert all(len(c)==12 for c in r["results"])
        calls = [(name,ns/1e6) for c in r["results"] for name,ns,_ in c]
        methods.update(name for name,v in calls)
        rounds.append((r["t"]-r["elapsed"]/1e9, r["t"], calls))
    else:
        assert r["complete"] == "soak"
        end = r["t"]
assert end-start >= 86400 and end >= rounds[-1][1]
interval = ["--since",str(int(start)), "--until",str(math.ceil(end))]
core = {}
for t,line in logs(os.environ["CORE_CONTAINER"],interval):
    m = re.search(r"UpdateTip: new best=([0-9a-f]{64}) height=(\d+)",line)
    if m and start <= t <= end:
        h = int(m[2])
        assert h not in core
        core[h] = (t,m[1])
index = {}
for t,line in logs(os.environ["LIVE_CONTAINER"],interval):
    m = re.search(r"batch from=(\d+) blocks=(\d+)",line)
    if m:
        for h in range(int(m[1]), int(m[1])+int(m[2])):
            assert h not in index
            index[h] = t
assert list(core)==list(range(min(core),max(core)+1))
assert core.keys()==index.keys()==notices.keys()
joined = []
for h,(t,bh) in core.items():
    assert all(v==bh for _,v in notices[h])
    joined.append(dict(height=h,block=bh,core=t,index_ms=(index[h]-t)*1000,
                       observed_ms=pct([(a-t)*1000 for a,_ in notices[h]])))
save("headers",joined)

merges = []
for t,line in logs(os.environ["IMPORT_CONTAINER"],[]):
    m = re.search(r"merge from=(\d+) merge_ms=(\d+)",line)
    if m:
        merges.append([t,int(m[1]),int(m[2])])
save("sync-merges",merges)
changes = []
pressure = []
prior = None
for r in rows(lab/"live-20261229T230536Z/samples.jsonl"):
    if r["time"]>end:
        break
    if r["time"] >= start:
        pressure.append((r["time"],r["host"]["io_stall"],r["host"]["memory_stall"],
                         float(r["cgroup"]["io.pressure"].split()[1].split("=")[1])))
    segments = {s[1] for s in r["index"].get("segments",[])}
    if prior and start <= r["time"] and prior-segments:
        changes.append(dict(time=r["time"],height=r["index"]["height"],
                            removed=len(prior-segments),added=len(segments-prior)))
    prior = segments
save("catalog-changes",changes)


def metric(s,k):
    return int(next(line.split()[1] for line in s.splitlines() if line.split()[0]==k))


def nvme(r,dev=os.environ["SSD_MAJ_MIN"]):
    line = next(s for s in r["io.stat"].splitlines() if s.startswith(dev+" "))
    return int(dict(pair.split("=") for pair in line.split()[1:])["rbytes"])


stats = list(rows(phase/"hematite-soak-100.stats"))
assert all(metric(r["memory.events"],"oom_kill")==0 for r in stats)
assert len({r["stat"].split()[0] for r in stats})==1


def window(lo,hi,whole=False):
    selected = [calls for a,b,calls in rounds if (a>=lo if whole else b>lo) and b<=hi]
    ss = [r for r in stats if lo<=r["time"]<=hi]
    return dict(from_utc=utc(lo),to_utc=utc(hi),rounds=len(selected),
                latency_ms=pct(v for calls in selected for _,v in calls),
                app_mb=pct(metric(r["status"],"RssAnon:")*1024/1e6 for r in ss),
                fds=pct(r["fds"] for r in ss),blocks=sum(lo<=t<hi for t in index.values()),
                nvme_read_mb=(nvme(ss[-1])-nvme(ss[0]))/1e6 if len(ss)>1 else None)


hourly = [window(start+i*3600, start+(i+1)*3600 if i<23 else end) for i in range(24)]
assert sum(w["rounds"] for w in hourly)==len(rounds)
save("hours",hourly)
spikes = []
for a,b,calls in rounds:
    slow = [m for m,v in calls if v>=100]
    ss = [r for r in stats if a-10.5<=r["time"]<=b+10.5]
    ps = [p for p in pressure if a<=p[0]<=b]
    spikes.append(dict(start=utc(a),end=utc(b),latency_ms=pct(v for m,v in calls),
        slow100=Counter(slow),slowest=max(calls,key=lambda x:x[1])[0],
        nvme_read_mb=(nvme(ss[-1])-nvme(ss[0]))/1e6,
        hdd_read_mb=(nvme(ss[-1],os.environ["HDD_MAJ_MIN"])-nvme(ss[0],os.environ["HDD_MAJ_MIN"]))/1e6,
        host_io10=max(p[1] for p in ps),host_memory10=max(p[2] for p in ps),
        app_io10=max(p[3] for p in ps),
        blocks=[h for h,t in index.items() if a<=t<=b],
        catalog_changes=sum(a<=x["time"]<=b+10.5 for x in changes)))
save("rounds",spikes)
groups = {}
for name,pred in [
    ("slow",lambda r:r["latency_ms"]["p99"]>=100),
    ("other",lambda r:r["latency_ms"]["p99"]<100),
    ("blocks",lambda r:r["blocks"]),
    ("segment_removal",lambda r:r["catalog_changes"]),
    ("neither",lambda r:not r["blocks"] and not r["catalog_changes"])]:
    g = [r for r in spikes if pred(r)]
    groups[name]=dict(rounds=len(g),slow_rounds=sum(r["latency_ms"]["p99"]>=100 for r in g),
        slow_calls=sum(sum(r["slow100"].values()) for r in g),
        **{k:median(r[k] for r in g) for k in ("nvme_read_mb","hdd_read_mb","host_io10","host_memory10","app_io10")})
save("groups",groups)
summary = dict(duration=end-start,methods=methods,overall=window(start,end),
    before=window(1798632318-3600,1798632318,True),comparison=window(1798632318,1798635915,True),
    freshness=window(1798646972,1798647491,True),slow100=Counter(m for a,b,c in rounds for m,v in c if v>=100),
    index_ms=pct(r["index_ms"] for r in joined),last_observed_ms=pct(r["observed_ms"]["maximum"] for r in joined),
    header_counts=Counter(r["observed_ms"]["n"] for r in joined),catalog_changes=len(changes),
    deep_merge_ms=pct(x[2] for x in merges),deep_merge_seconds=sum(x[2] for x in merges)/1000,
    longest_merge=max(merges,key=lambda x:x[2]),stats=len(stats))
save("summary",summary)
print(summary)

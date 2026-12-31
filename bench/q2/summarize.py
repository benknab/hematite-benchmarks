"""Rebuild the public-facing CSVs from recorded per-run histograms."""
import csv
import gzip
import json
from statistics import median
import sys

assert __debug__
chains = ("regtest","mainnet")
methods = [
    "rest-tx","rest-proof","rest-normal","rest-normal-txs","rest-normal-utxo",
    "rest-busy","rest-busy-txs","rest-busy-utxo","rest-block","rest-tip",
    "el-tx","el-proof","el-normal-balance","el-normal-history","el-busy-history",
    "el-busy-unspent","el-busy-balance",
]
published = dict(zip(methods, [
    198000,21800,223000,142000,223000,190000,23600,38300,26400,229000,
    225000,21900,225000,224000,75700,93200,195000], strict=True))
randomized = [f"{p}-{d}" for p in ("rest","el") for d in ("height","uniform","recent")]
long = ["el-tx","rest-tx","el-uniform","rest-uniform"]


def quantile(row,p):
    seen = 0
    for us,n in row["us"]:
        seen += n
        if seen*100 >= p*row["count"]:
            assert us < 100000, "percentile in overflow bin"
            return us
    raise ValueError("truncated histogram")


def write(name,items):
    with open(name+".csv","x",newline="") as f:
        writer = csv.DictWriter(f, fieldnames=items[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(items)


rows = {}
errors = []
for file in sys.argv[1:]:
    with (gzip.open(file,"rt") if file.endswith(".gz") else open(file)) as stream:
        for r in map(json.loads,stream):
            key = r["seconds"],r["method"],r["trial"],r["chain"]
            if r["error"] or not min(r["threads"]):
                errors.append(key)
                continue
            assert key not in rows and len(r["threads"])==32
            assert r["count"]==sum(r["threads"])==sum(n for us,n in r["us"])
            assert r["elapsed"]>=r["seconds"] and r["stop"]>r["start"]
            assert r["seed"]==20270103+r["trial"]
            r["rate"] = r["count"]/r["seconds"]
            rows[key] = r

results = []
pairs = []
for seconds,names in [(1,methods+randomized),(60,long)]:
    for name in names:
        indices = list(range(6)) if seconds==1 else [long.index(name)]
        rates = {}
        sizes = {}
        for chain in chains:
            sample = [rows[seconds,name,i,chain] for i in indices]
            rates[chain] = [r["rate"] for r in sample]
            sizes[chain] = median(r["bytes"]/r["count"] for r in sample)
            results.append(dict(method=name,seconds=seconds,chain=chain,runs=len(sample),
                median_rps=round(median(rates[chain]),2),min_rps=round(min(rates[chain]),2),
                max_rps=round(max(rates[chain]),2),mean_body_bytes=round(sizes[chain],2),
                **{f"p{p}_us":median(quantile(r,p) for r in sample) for p in (50,95,99)},
                max_us=round(max(r["max_ns"] for r in sample)/1000,3),
                client_cores=round(median(r["client_cores"] for r in sample),3),
                min_thread_share_pct=round(min(min(r["threads"])/r["count"] for r in sample)*100,3)))
        # Tip and address metadata remain comparable by meaning even at small
        # absolute byte differences. Suppress deltas for larger, variable pages.
        eligible = name in methods and (name=="rest-tip" or
            max(sizes.values()) <= 1.10*min(sizes.values()))
        deltas = [100*(m/r-1) for r,m in zip(rates["regtest"],rates["mainnet"])]
        for i in indices:
            a,b = [rows[seconds,name,i,c] for c in chains]
            assert (a["stop"] <= b["start"] if i%2==0 else b["stop"] <= a["start"])
        pairs.append(dict(method=name,seconds=seconds,
                          regtest_rps=round(median(rates["regtest"]),2),
                          mainnet_rps=round(median(rates["mainnet"]),2),
                          median_paired_pct=round(median(deltas),2) if eligible else "",
                          min_paired_pct=round(min(deltas),2) if eligible else "",
                          max_paired_pct=round(max(deltas),2) if eligible else ""))
assert len(rows)==284
print("accepted",len(rows),"checked replies",sum(r["count"] for r in rows.values()),"excluded",errors)
write("summary",results)
write("pairs",pairs)
write("published",[dict(method=k,upstream_regtest_rps=v) for k,v in published.items()])

"""Join header receipts to Docker log timestamps on the same host clock."""
from datetime import datetime
import os
import json
import math
import re
import statistics
import subprocess


def logs(container):
    raw = subprocess.check_output(["docker", "logs", "--timestamps", "--since",
        str(int(start["time"])-1), container], stderr=subprocess.STDOUT, text=True)
    for line in raw.splitlines():
        stamp, _, text = line.partition(" ")
        if stamp.endswith("Z"):
            yield datetime.fromisoformat(stamp[:-1]+"+00:00").timestamp(), text


with open("notify.jsonl") as stream:
    start = json.loads(next(stream))
    events = list(map(json.loads, stream))
core = {m[1]: t for t, line in logs(os.environ["CORE_CONTAINER"])
        if (m := re.search(r"UpdateTip: new best=([0-9a-f]{64})", line))}
index = {}
for t, line in logs(os.environ["LIVE_CONTAINER"]):
    if m := re.search(r"batch from=(\d+) blocks=(\d+)", line):
        for h in range(int(m[1]), int(m[1])+int(m[2])):
            index[h] = t
for i, row in enumerate(events):
    h = row["height"]
    assert h == start["start"]["height"]+i+1
    t = core[row["block"]]
    delays = sorted((x/1e9-t)*1000 for x in row["arrivals"])
    assert len(delays) == start["clients"] and delays[0] >= 0
    print(json.dumps(dict(height=h, clients=len(delays), index_ms=(index[h]-t)*1000,
                          first_ms=delays[0], median_ms=statistics.median(delays),
                          p99_ms=delays[math.ceil(.99*len(delays))-1], last_ms=delays[-1])))
assert len(events) == 10, "need ten live headers"

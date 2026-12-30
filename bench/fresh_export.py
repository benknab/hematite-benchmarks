"""Export timings with opaque case numbers; leave transaction IDs on the host."""
import hashlib
import json
from pathlib import Path

root = Path("freshness-data")
root.mkdir()
for folder in ("unsupported", "unscreened", "."):
    (root/folder).mkdir(exist_ok=True)
    ids = {}
    for name in ("core.jsonl", "electrs.jsonl", "hematite.jsonl"):
        with (root/folder/name).open("x") as dest:
            for line in (Path(folder)/name).read_text().splitlines():
                row = json.loads(line)
                row.pop("key", None)
                if "tx" in row:
                    row["tx"] = ids.setdefault(row["tx"], len(ids))
                print(json.dumps(row), file=dest)
report = json.loads(Path("report.json").read_text())
(root/"report.json").write_text(json.dumps(report, indent=2)+"\n")
files = sorted(x for x in root.rglob("*") if x.is_file())
with (root/"SHA256SUMS").open("x") as sums:
    for path in files:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), " "+str(path.relative_to(root)), file=sums)

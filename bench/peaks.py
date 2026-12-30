"""Reconstruct script peaks directly from the immutable reference tables."""
import os
import bisect
import json
import mmap
from pathlib import Path
import struct

root = Path(os.environ["SSD_MOUNT"]) / "hematite-19eb5c7-undo/mainnet"
scripts = json.load(open("canonical.json"))["scripts"]
coins = [{} for _ in scripts]
peaks = [0]*len(scripts)
counts = [0]*len(scripts)


def align(n):
    return (n+7)//8*8


def end(at, n, stride):
    return align(at+n*stride)+(n+255)//256*8


def scan(raw):
    magic, _, blocks, _, txs, spends, rows, keys, size = struct.unpack_from("<8s4I4Q", raw)
    assert magic == b"HEMATIT2" and size == len(raw)
    tx_index = align(align(64+148*blocks)+36*txs)
    history = end(align(end(tx_index, txs, 12)+12*blocks), spends, 16)
    table = history+24*rows
    assert end(table, keys, 20) == size
    firsts = struct.unpack_from(f"<{blocks}I", raw, 64+144*blocks)
    for i, row in enumerate(scripts):
        key = struct.unpack_from(">QQ", bytes.fromhex(row["script"]))
        j = bisect.bisect_left(range(keys), key,
            key=lambda k: struct.unpack_from("<QQ", raw, table+20*k))
        if j == keys or struct.unpack_from("<QQ", raw, table+20*j) != key:
            continue
        start, = struct.unpack_from("<I", raw, table+20*j+16)
        stop = rows if j+1 == keys else struct.unpack_from("<I", raw, table+20*j+36)[0]
        pending = []
        block = last = None
        for at in range(start, stop):
            tx, slot, value, prev, pos = struct.unpack_from("<IIQII", raw, history+24*at)
            height = bisect.bisect_right(firsts, tx)
            if height != block:
                for out, amount in pending:
                    assert coins[i].pop(out) == amount
                pending.clear()
                block = height
            counts[i] += tx != last
            last = tx
            if slot & 0x80000000:
                pending.append(((prev, pos), value))
            else:
                coins[i][tx, slot] = value
                peaks[i] = max(peaks[i], len(coins[i]))
        for out, amount in pending:
            assert coins[i].pop(out) == amount


for line in (root/"manifest").read_text().splitlines():
    if line.startswith("segment "):
        with (root/(line.split()[1]+".seg")).open("rb") as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
                scan(raw)
for i, row in enumerate(scripts):
    assert (counts[i], len(coins[i]), sum(coins[i].values())) == (
        row["history"], row["utxos"], row["balance"]), i
print(json.dumps(peaks))

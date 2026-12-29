"""Replay a completed index's RPC tail in a disposable container.

Mount /stock (the mainnet index), /blocks, /node/.cookie and /hematite
read-only. Use an empty writable /tmp. Pass Core's private RPC host:port.
"""
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time


def segments(root):
    for line in (root / "manifest").read_text().splitlines():
        if line.startswith("segment "):
            _, ident, height, count, _ = line.split()
            yield line, root / f"{ident}.seg", int(height), int(count)


def rows(root):
    for _, path, height, count in segments(root):
        if height + count <= first:
            continue
        with path.open("rb") as table:
            table.seek(64)
            for h in range(height, height + count):
                row = table.read(144)
                if h < first or h >= end:
                    continue
                file, size, offset = struct.unpack_from("<IIQ", row, 120)
                with (root / f"{file}.blk").open("rb") as blocks:
                    blocks.seek(offset)
                    raw = blocks.read(size)
                    assert len(raw) == size
                # File names and offsets can change when batch boundaries move.
                yield h, row[:120], row[136:], raw


stock = Path("/stock")
manifest = (stock / "manifest").read_text().splitlines()[:2]
first = None
with tempfile.TemporaryDirectory() as work:
    ix = Path(work) / "mainnet"
    ix.mkdir()
    for line, path, height, count in segments(stock):
        end = height + count
        with path.open("rb") as table:
            table.seek(64 + 120)
            file, = struct.unpack("<I", table.read(4))
        if not file & 0x80000000:
            if first is None:
                first = height
        else:
            assert first is None, "expected a contiguous copied tail"
            manifest.append(line)
            (ix / path.name).symlink_to(path)
    assert first and end > first
    (ix / "manifest").write_text("\n".join(manifest + ["end", ""]))
    start = time.monotonic()
    proc = subprocess.Popen([
        "/hematite", "--spenttxouts", "--daemon-dir", "/node",
        "--daemon-rpc-addr", sys.argv[1], "--blocks-dir", "/blocks",
        "--db-dir", work,
    ], stderr=subprocess.PIPE, text=True)
    try:
        at = first
        for line in proc.stderr:
            print(line, end="", flush=True)
            if line.startswith(("sync:", "merge ", "indexed ")):
                continue
            batch = re.match(r"batch from=(\d+) blocks=(\d+) read_ms=\d+ undo_ms=(\d+) append_ms=\d+ source=rpc", line)
            assert batch and int(batch[1]) == at and int(batch[3]) > 0, line
            at += int(batch[2])
            if at >= end:
                break
        assert at >= end
        print("RPC replay seconds:", time.monotonic() - start)
    finally:
        proc.kill()
        proc.wait()
    for h, (actual, expected) in enumerate(zip(rows(ix), rows(stock), strict=True), first):
        assert actual == expected and actual[0] == h, h
    assert h == end - 1
    print("Verified raw blocks, headers and transaction ranges:", first, "through", h)

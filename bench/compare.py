"""Matched sequential reads on the deployed Electrum servers, one socket at a time."""
import hashlib
import json
import sys

from wallet import Client, check_proof, emit, sha2


def measure(data, n):
    client = Client()
    def call(method, *params):
        (value,), ns, size = client.call("blockchain."+method, [params])
        return value, ns, size

    def record(method, i, result, ns, size):
        raw = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
        emit(method=method, case=i, ns=ns, size=size, digest=hashlib.sha256(raw).hexdigest())

    (tip, ns, _) = call("headers.subscribe")
    emit(height=tip["height"], block=sha2(bytes.fromhex(tip["hex"]))[::-1].hex(), tip_ns=ns)
    for i, row in enumerate(data["cases"][:n]):
        tx, h = row["txid"], row["height"]
        if i < 500:
            header, ns, size = call("block.header", h)
            assert header == row["header"]
            record("header", i, header, ns, size)
            proof, ns, size = call("transaction.get_merkle", tx, h)
            check_proof(proof, row, bytes.fromhex(header))
            record("proof", i, [proof["pos"], proof["merkle"]], ns, size)
        raw, ns, size = call("transaction.get", tx)
        assert hashlib.sha256(bytes.fromhex(raw)).hexdigest() == row["digest"]
        record("transaction", i, raw, ns, size)
    for i, row in enumerate(data["scripts"]):
        if not (i < 20 or 500 <= i < 600):
            continue
        key = bytes.fromhex(row["script"])[::-1].hex()
        status, ns, size = call("scripthash.subscribe", key)
        assert bool(status) == bool(row["history"])
        record("subscribe", i, status, ns, size)
        history, ns, size = call("scripthash.get_history", key)
        assert len(history) == row["history"]
        if history:
            assert any(r["tx_hash"] == row["txid"] and r["height"] == row["height"] for r in history)
            text = "".join(f"{r['tx_hash']}:{r['height']}:" for r in history)
            assert hashlib.sha256(text.encode()).hexdigest() == status
        record("history", i, sorted((r["tx_hash"], r["height"]) for r in history), ns, size)
        balance, ns, size = call("scripthash.get_balance", key)
        assert balance == dict(confirmed=row["balance"], unconfirmed=0)
        record("balance", i, balance, ns, size)
        coins, ns, size = call("scripthash.listunspent", key)
        assert len(coins) == row["utxos"] and sum(c["value"] for c in coins) == row["balance"]
        record("utxos", i, sorted((c["tx_hash"], c["tx_pos"], c["height"], c["value"])
                                  for c in coins), ns, size)
    client.close()
    emit(complete=True)


if __name__ == "__main__":
    measure(json.load(open("/current.json")), int(sys.argv[1]))

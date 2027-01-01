"""Replay the additional funding output verified in Core block 982539."""
from hashlib import sha256
import json
from pathlib import Path
from client import status


def update(raw):
    assert sha256(raw).hexdigest()=="2d9ddb060425c28ad613a5c52e0ae05b7bfa8f61bad5b31e854d28c82f8b991c"
    data = json.loads(raw)
    row = data["rows"][9783]
    row["history"].append(dict(height=982539,tx_hash="2c5f6f20144832a286e5bfedb1c429f28014f6a94a5be463037edee6fca8df76"))
    row["status"] = status(row["history"])
    data["top"] = 982539
    data["tip"] = data["anchors"]["982539"] = "00000000000000000000e8e62b2ae6b1072acf7fea39c7458b1e1b4332c047cb"
    result = json.dumps(data,separators=(",",":")).encode()
    assert sha256(result).hexdigest()=="1b38ee1bc4ab839d3b0f336a9a8266d38b92f978bba85cddc17ab0186ddef4ee"
    return result


if __name__=="__main__":
    raw = Path("private/wallet.json").read_bytes()
    with open("private/updated.json","xb") as out:
        out.write(update(raw))

"""Probe electrs' queue with paired idle and immediate pings on one socket."""
import http.client
import re
import time

from wallet import Client, emit


def metrics():
    conn = http.client.HTTPConnection("127.0.0.1", 4224, timeout=5)
    conn.request("GET", "/metrics")
    response = conn.getresponse()
    assert response.status == 200
    result = {}
    for line in response.read().decode().splitlines():
        match = re.fullmatch(r'electrs_(?:server_loop|rpc)_duration_(count|sum)'
                             r'\{(?:step|method)="(sync|notify|handle|server.ping)"\} (.+)', line)
        if match:
            result[match[2]+"_"+match[1]] = float(match[3])
    conn.close()
    assert len(result) == 8
    return result


c = Client()
try:
    for trial in range(10):
        # Vary client think time, not the server's synchronization settings.
        for gap in (0.8, 0, 0.15, 0):
            time.sleep(gap)
            before = metrics()
            values, ns, _ = c.call("server.ping", [[]])
            assert values == [None]
            after = metrics()
            emit(trial=trial, gap=gap, ms=ns/1e6,
                 delta={k: after[k]-v for k, v in before.items()})
finally:
    c.close()

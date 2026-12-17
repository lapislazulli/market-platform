"""Small HTTP load test: N threads, keep-alive connections, latency percentiles.

    python3 loaders/loadtest.py --port 8102 --path "/v1/orders?limit=20" --threads 16 --seconds 15
Uses the dev ports (docker-compose.dev.yml), which bypass the gateway rate limit, so the service itself is measured.
"""
import argparse
import http.client
import json
import statistics
import threading
import time
import urllib.request

from common import GATEWAY, Api


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8102)
    ap.add_argument("--path", default="/v1/orders?limit=20")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--seconds", type=int, default=15)
    ap.add_argument("--user", default="analyst@market.test")
    a = ap.parse_args()

    headers = {"Authorization": "Bearer " + Api(a.user).token()}
    lat, errors, lock = [], [0], threading.Lock()
    stop = time.time() + a.seconds

    def worker():
        conn = http.client.HTTPConnection("localhost", a.port, timeout=30)
        mine = []
        while time.time() < stop:
            t = time.perf_counter()
            try:
                conn.request("GET", a.path, headers=headers)
                r = conn.getresponse(); r.read()
                ok = r.status == 200
            except Exception:
                ok = False
                conn.close(); conn = http.client.HTTPConnection("localhost", a.port, timeout=30)
            mine.append((time.perf_counter() - t) * 1000)
            if not ok:
                with lock:
                    errors[0] += 1
        with lock:
            lat.extend(mine)

    threads = [threading.Thread(target=worker) for _ in range(a.threads)]
    t0 = time.time()
    [t.start() for t in threads]; [t.join() for t in threads]
    elapsed = time.time() - t0
    lat.sort()
    pct = lambda p: lat[min(len(lat) - 1, int(len(lat) * p))]
    print("%s  threads=%d  %ds" % (a.path, a.threads, a.seconds))
    print("  requests %d   errors %d   throughput %.0f req/s" % (len(lat), errors[0], len(lat) / elapsed))
    print("  latency ms   p50 %.1f   p95 %.1f   p99 %.1f   max %.1f" % (pct(0.5), pct(0.95), pct(0.99), lat[-1]))


if __name__ == "__main__":
    main()

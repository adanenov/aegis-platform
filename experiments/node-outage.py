#!/usr/bin/env python3
"""Measure how long NovaStore is unreachable for a customer while a node is down.

Usage: python3 experiments/node-outage.py [NODE] [SECONDS]
Stops the node container, probes the shop twice a second, then starts the node again.
"""

import subprocess
import sys
import time
import urllib.request

NODE = sys.argv[1] if len(sys.argv) > 1 else "k3d-aegis-agent-0"
SECONDS = int(sys.argv[2]) if len(sys.argv) > 2 else 120
URL = "http://127.0.0.1:8080/api/products"


def run(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def probe() -> bool:
    req = urllib.request.Request(URL, headers={"Host": "shop.aegis.localhost"})
    try:
        with urllib.request.urlopen(req, timeout=2):
            return True
    except Exception:
        return False


if not probe():
    sys.exit("NovaStore is not reachable before the test, nothing to measure")

print(f"Pods on {NODE} before the test:")
print(run("kubectl", "get", "pods", "-A", "--field-selector", f"spec.nodeName={NODE}"))

results: list[tuple[float, bool]] = []
start = time.time()
try:
    run("docker", "stop", NODE)
    start = time.time()
    while time.time() - start < SECONDS:
        began = time.time()
        results.append((began - start, probe()))
        time.sleep(max(0.0, 0.5 - (time.time() - began)))
finally:
    run("docker", "start", NODE)

failed = [t for t, ok in results if not ok]
print(f"Failed probes: {len(failed)} of {len(results)}")
if failed:
    # Single slow probes are the k3d balancer retrying the dead node, not an outage
    streak_end = failed[0]
    for t in failed:
        if t - streak_end > 5:
            break
        streak_end = t
    print(f"Continuous problems lasted about {streak_end - failed[0]:.0f}s")

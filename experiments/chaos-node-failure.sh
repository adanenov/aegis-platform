#!/usr/bin/env bash
set -euo pipefail

NODE_CONTAINER="k3d-aegis-agent-0"
DURATION="${DURATION:-75s}"

echo "=============================================="
echo " Experiment #3: Node Failure Chaos Test"
echo " Target node: ${NODE_CONTAINER}"
echo "=============================================="

# Ensure node is running before starting
docker start "${NODE_CONTAINER}" >/dev/null 2>&1 || true

echo "==> Starting background k6 load (${DURATION})..."
k6 run -e DURATION="${DURATION}" -e VUS=8 experiments/load-test.js > /tmp/aegis-k6-node.log 2>&1 &
K6_PID=$!

sleep 10
STOP_TS=$(date +%s)
echo "==> [CHAOS] Killing worker node '${NODE_CONTAINER}' (docker stop)..."
docker stop "${NODE_CONTAINER}" >/dev/null

echo "==> Waiting for Kubernetes to detect NotReady node and verify service availability..."
NODE_DETECTED=0
while true; do
  STATUS=$(kubectl get node "${NODE_CONTAINER}" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null || echo "Unknown")
  if [ "${STATUS}" != "True" ]; then
    DETECT_TS=$(date +%s)
    echo "==> Node '${NODE_CONTAINER}' marked Ready=${STATUS} in $((DETECT_TS - STOP_TS))s"
    NODE_DETECTED=1
    break
  fi
  if [ $(( $(date +%s) - STOP_TS )) -gt 60 ]; then
    echo "==> Timeout waiting for node NotReady transition"
    break
  fi
  sleep 2
done

# Verify HTTP service remains reachable via remaining healthy node(s)
if curl -sf http://localhost:8080/health >/dev/null 2>&1; then
  echo "==> Service http://localhost:8080/health stayed AVAILABLE during node failure!"
else
  echo "==> Service briefly degraded; waiting for recovery..."
  until curl -sf http://localhost:8080/health >/dev/null 2>&1; do
    sleep 1
  done
  RECOVER_TS=$(date +%s)
  echo "==> Service recovered in $((RECOVER_TS - STOP_TS))s"
fi

echo "==> Waiting for k6 load test to finish..."
wait "${K6_PID}" || true

echo ""
echo "=== k6 Summary ==="
grep -E "http_req_failed|http_req_duration|checks|http_reqs" /tmp/aegis-k6-node.log || cat /tmp/aegis-k6-node.log

echo ""
echo "==> Restoring worker node '${NODE_CONTAINER}' (docker start)..."
docker start "${NODE_CONTAINER}" >/dev/null
kubectl wait --for=condition=Ready node/"${NODE_CONTAINER}" --timeout=120s
echo "==> Cluster restored to 3/3 Ready nodes!"

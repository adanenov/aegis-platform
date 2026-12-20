#!/usr/bin/env bash
set -euo pipefail

echo "=============================================="
echo " Experiment #4: Bad Release -> Canary Auto-Rollback"
echo "=============================================="

# Temporarily pause ArgoCD auto-sync so we can inject a faulty canary revision cleanly
kubectl -n argocd patch application aegis-app --type merge \
  -p '{"spec":{"syncPolicy":{"automated":null}}}' >/dev/null 2>&1 || true

cleanup() {
  echo "==> Cleaning up: restoring stable Rollout (FAULT_RATE=0.0) and ArgoCD auto-sync..."
  kubectl -n app patch rollout aegis-app --type json \
    -p '[{"op":"replace","path":"/spec/template/spec/containers/0/env/2/value","value":"0.0"}]' >/dev/null 2>&1 || true
  kubectl -n argocd patch application aegis-app --type merge \
    -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}' >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "==> Starting background k6 load (110s) so Prometheus collects real 5xx error metrics..."
k6 run -e DURATION=110s -e VUS=6 experiments/load-test.js > /tmp/aegis-k6-canary.log 2>&1 &
K6_PID=$!

sleep 5
START_TS=$(date +%s)
echo "==> Deploying FAULTY canary release (FAULT_RATE=0.8 -> 80% HTTP 500)..."
kubectl -n app patch rollout aegis-app --type json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/env/2/value","value":"0.8"}]'

echo "==> Watching Argo Rollouts Canary Analysis & Automatic Rollback..."
ABORTED=0
for _ in $(seq 1 50); do
  PHASE=$(kubectl -n app get rollout aegis-app -o jsonpath='{.status.phase}' 2>/dev/null || echo "")
  MSG=$(kubectl -n app get rollout aegis-app -o jsonpath='{.status.message}' 2>/dev/null || echo "")
  echo "  [+$(( $(date +%s) - START_TS ))s] Rollout phase: ${PHASE} ${MSG}"
  if [ "${PHASE}" = "Degraded" ]; then
    END_TS=$(date +%s)
    echo ""
    echo "=============================================="
    echo " AUTO-ROLLBACK TRIGGERED in $((END_TS - START_TS)) seconds!"
    echo " Reason: ${MSG}"
    echo "=============================================="
    ABORTED=1
    break
  fi
  sleep 3
done

if [ "${ABORTED}" -eq 0 ]; then
  echo "WARNING: Rollout did not reach Degraded within timeout. Check AnalysisRuns:"
fi

echo ""
echo "=== AnalysisRuns ==="
kubectl -n app get analysisrun

wait "${K6_PID}" || true
echo ""
echo "=== k6 Summary ==="
grep -E "http_req_failed|http_req_duration|checks|http_reqs" /tmp/aegis-k6-canary.log || true

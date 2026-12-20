#!/usr/bin/env bash
set -euo pipefail

BACKUP_NAME="${1:-}"
if [ -z "${BACKUP_NAME}" ]; then
  BACKUP_NAME=$(kubectl -n velero get backups -l workload=novastore-shop \
    --sort-by=.metadata.creationTimestamp \
    -o jsonpath='{range .items[?(@.status.phase=="Completed")]}{.metadata.name}{"\n"}{end}' \
    | tail -n 1)
fi

if [ -z "${BACKUP_NAME}" ]; then
  echo "ERROR: No Completed Velero backups found for NovaStore. Run 'make backup' first."
  exit 1
fi

RESTORE_NAME="novastore-restore-$(date +%Y%m%d-%H%M%S)"
START_TS=$(date +%s)

echo "==> [DR] Starting NovaStore recovery from backup '${BACKUP_NAME}'..."
echo "    (Notice: Aegis Control Portal on http://aegis.localhost:8080 stays 100% ONLINE!)"

# 1. Pause ArgoCD automated sync for novastore-shop during restore
kubectl -n argocd patch application novastore-shop --type merge \
  -p '{"spec":{"syncPolicy":{"automated":null}}}' >/dev/null 2>&1 || true

# 2. Simulate catastrophic loss of NovaStore namespace & PostgreSQL database
if kubectl get ns shop >/dev/null 2>&1; then
  echo "==> [DR] Deleting namespace 'shop' (NovaStore + PostgreSQL orders DB)..."
  kubectl delete ns shop --wait=true --timeout=120s
fi

# 3. Trigger Velero Restore
echo "==> [DR] Creating Velero Restore '${RESTORE_NAME}'..."
cat <<EOF | kubectl apply -f -
apiVersion: velero.io/v1
kind: Restore
metadata:
  name: ${RESTORE_NAME}
  namespace: velero
spec:
  backupName: ${BACKUP_NAME}
  includedNamespaces:
    - shop
  restorePVs: true
EOF

# 4. Wait for Velero Restore to finish
while true; do
  PHASE=$(kubectl -n velero get restore "${RESTORE_NAME}" -o jsonpath='{.status.phase}' 2>/dev/null || echo "")
  case "${PHASE}" in
    Completed|PartiallyFailed)
      echo "==> [DR] Velero Restore phase: ${PHASE}"
      break
      ;;
    Failed|FailedValidation)
      echo "ERROR: Restore '${RESTORE_NAME}' failed with phase: ${PHASE}"
      kubectl -n velero describe restore "${RESTORE_NAME}" | tail -n 25
      exit 1
      ;;
    *)
      echo "  Restore status: ${PHASE:-InProgress}..."
      sleep 3
      ;;
  esac
done

# 5. Wait for PostgreSQL and novastore-shop pods to become Ready
echo "==> [DR] Waiting for NovaStore PostgreSQL and web pods to be Ready..."
kubectl -n shop wait --for=condition=ready pod -l app=shop-postgres --timeout=180s
kubectl -n shop wait --for=condition=ready pod -l app=novastore-shop --timeout=180s

# 6. Re-enable ArgoCD automated sync
kubectl -n argocd patch application novastore-shop --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}' >/dev/null 2>&1 || true

# 7. Verify HTTP /ready endpoint via Traefik Ingress
echo "==> [DR] Verifying NovaStore HTTP readiness..."
until curl -sf -H "Host: shop.aegis.localhost" http://127.0.0.1:8080/ready >/dev/null 2>&1; do
  sleep 2
done

END_TS=$(date +%s)
RTO=$((END_TS - START_TS))

echo ""
echo "=============================================="
echo " NovaStore Disaster Recovery COMPLETED!"
echo " Backup used : ${BACKUP_NAME}"
echo " Measured RTO: ${RTO} seconds"
echo "=============================================="
echo "Restored customer orders from PostgreSQL:"
curl -s -H "Host: shop.aegis.localhost" http://127.0.0.1:8080/api/orders
echo ""

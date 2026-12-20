#!/usr/bin/env bash
set -euo pipefail

BACKUP_NAME="${1:-}"
if [ -z "${BACKUP_NAME}" ]; then
  BACKUP_NAME=$(kubectl -n velero get backups \
    --sort-by=.metadata.creationTimestamp \
    -o jsonpath='{range .items[?(@.status.phase=="Completed")]}{.metadata.name}{"\n"}{end}' \
    | tail -n 1)
fi

if [ -z "${BACKUP_NAME}" ]; then
  echo "ERROR: No Completed Velero backups found. Run 'make backup' first."
  exit 1
fi

RESTORE_NAME="aegis-restore-$(date +%Y%m%d-%H%M%S)"
START_TS=$(date +%s)

echo "==> [DR] Starting recovery from backup '${BACKUP_NAME}'..."

# 1. Pause ArgoCD automated sync during restore to prevent PVC/pod race
kubectl -n argocd patch application aegis-app --type merge \
  -p '{"spec":{"syncPolicy":{"automated":null}}}' >/dev/null 2>&1 || true

# 2. Ensure namespace 'app' is cleanly removed before restore if requested or already deleted
if kubectl get ns app >/dev/null 2>&1; then
  echo "==> [DR] Deleting existing namespace 'app' to perform clean restore..."
  kubectl delete ns app --wait=true --timeout=120s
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
    - app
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

# 5. Wait for PostgreSQL and aegis-app pods to become Ready
echo "==> [DR] Waiting for PostgreSQL and aegis-app pods to be Ready..."
kubectl -n app wait --for=condition=ready pod -l app=aegis-postgres --timeout=180s
kubectl -n app wait --for=condition=ready pod -l app=aegis-app --timeout=180s

# 6. Re-enable ArgoCD automated sync
kubectl -n argocd patch application aegis-app --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}' >/dev/null 2>&1 || true

# 7. Verify HTTP /ready endpoint
echo "==> [DR] Verifying HTTP readiness on http://localhost:8080/ready..."
until curl -sf http://localhost:8080/ready >/dev/null 2>&1; do
  sleep 2
done

END_TS=$(date +%s)
RTO=$((END_TS - START_TS))

echo ""
echo "=============================================="
echo " Disaster Recovery COMPLETED!"
echo " Backup used : ${BACKUP_NAME}"
echo " Measured RTO: ${RTO} seconds"
echo "=============================================="
echo "Restored items from PostgreSQL:"
curl -s http://localhost:8080/api/items
echo ""

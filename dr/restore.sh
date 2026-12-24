#!/usr/bin/env bash
set -euo pipefail

# Completed backups that include namespace 'shop' (manual and scheduled), oldest first
BACKUPS=$(kubectl -n velero get backups --sort-by=.metadata.creationTimestamp \
  -o jsonpath='{range .items[?(@.status.phase=="Completed")]}{.metadata.name}{" "}{.spec.includedNamespaces[*]}{"\n"}{end}' \
  | awk '{ for (i = 2; i <= NF; i++) if ($i == "shop") { print $1; break } }')

if [ -z "${BACKUPS}" ]; then
  echo "ERROR: No Completed Velero backups found for NovaStore. Run 'make backup' first."
  exit 1
fi

BACKUP_NAME="${1:-$(tail -n 1 <<<"${BACKUPS}")}"
# Validate before anything is deleted
if ! grep -Fxq -- "${BACKUP_NAME}" <<<"${BACKUPS}"; then
  echo "ERROR: '${BACKUP_NAME}' is not a Completed backup of namespace 'shop'. Available:"
  echo "${BACKUPS}"
  exit 1
fi

RESTORE_NAME="novastore-restore-$(date +%Y%m%d-%H%M%S)"
START_TS=$(date +%s)

echo "==> [DR] Starting NovaStore recovery from backup '${BACKUP_NAME}'..."
echo "    (Notice: Aegis Control Portal on http://aegis.localhost:8080 stays 100% ONLINE!)"

set_autosync() {
  kubectl -n argocd patch application novastore-shop --type merge \
    -p "{\"spec\":{\"syncPolicy\":{\"automated\":$1}}}" >/dev/null
}
AUTOSYNC_ON='{"prune":true,"selfHeal":true}'
NS_DELETED=0

on_exit() {
  local code=$?
  [ "${code}" -eq 0 ] && return
  if [ "${NS_DELETED}" -eq 0 ]; then
    echo "==> [DR] Aborted before deletion; re-enabling ArgoCD auto-sync..."
    set_autosync "${AUTOSYNC_ON}" || echo "WARNING: could not re-enable ArgoCD auto-sync."
  else
    # Auto-sync now would recreate the shop with an EMPTY database
    echo "ERROR: Recovery did not finish. ArgoCD auto-sync is left as is to avoid deploying an empty DB."
    echo "  Retry:             bash dr/restore.sh ${BACKUP_NAME}"
    echo "  Restore auto-sync: make gitops-bootstrap"
  fi
}
trap on_exit EXIT

# 1. Pause ArgoCD automated sync for novastore-shop during restore
set_autosync null

# 2. Simulate catastrophic loss of NovaStore namespace & PostgreSQL database
if kubectl get ns shop >/dev/null 2>&1; then
  echo "==> [DR] Deleting namespace 'shop' (NovaStore + PostgreSQL orders DB)..."
  NS_DELETED=1
  kubectl delete ns shop --wait=true --timeout=120s
fi

NS_DELETED=1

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

# A failed volume leaves PostgreSQL waiting forever, so stop right away with the reason
FAILED_VOLUMES=$(kubectl -n velero get podvolumerestores -l velero.io/restore-name="${RESTORE_NAME}" \
  -o jsonpath='{range .items[?(@.status.phase=="Failed")]}{.spec.pod.name}/{.spec.volume}: {.status.message}{"\n"}{end}')
if [ -n "${FAILED_VOLUMES}" ]; then
  echo "ERROR: Velero did not restore these volumes:"
  echo "${FAILED_VOLUMES}"
  exit 1
fi

# 5. Wait for PostgreSQL and novastore-shop pods to become Ready
echo "==> [DR] Waiting for NovaStore PostgreSQL and web pods to be Ready..."
kubectl -n shop wait --for=condition=ready pod -l app=shop-postgres --timeout=180s
kubectl -n shop wait --for=condition=ready pod -l app=novastore-shop --timeout=180s

# 6. Re-enable ArgoCD automated sync
set_autosync "${AUTOSYNC_ON}"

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

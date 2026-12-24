#!/usr/bin/env bash
set -euo pipefail

BACKUP_NAME="novastore-backup-$(date +%Y%m%d-%H%M%S)"
START_TS=$(date +%s)

echo "==> Creating Velero backup '${BACKUP_NAME}' (namespace: shop + NovaStore PostgreSQL PVC)..."

cat <<EOF | kubectl apply -f -
apiVersion: velero.io/v1
kind: Backup
metadata:
  name: ${BACKUP_NAME}
  namespace: velero
  labels:
    project: aegis-platform
    workload: novastore-shop
spec:
  includedNamespaces:
    - shop
  # Старые canary-проверки после восстановления запускались бы заново
  excludedResources:
    - analysisruns.argoproj.io
    - jobs.batch
  defaultVolumesToFsBackup: true
  storageLocation: default
  ttl: 168h0m0s
EOF

echo "==> Waiting for backup '${BACKUP_NAME}' to complete..."
while true; do
  PHASE=$(kubectl -n velero get backup "${BACKUP_NAME}" -o jsonpath='{.status.phase}' 2>/dev/null || echo "")
  case "${PHASE}" in
    Completed)
      END_TS=$(date +%s)
      echo "=============================================="
      echo " Backup '${BACKUP_NAME}' COMPLETED in $((END_TS - START_TS))s"
      echo "=============================================="
      exit 0
      ;;
    PartiallyFailed|Failed|FailedValidation)
      echo "ERROR: Backup '${BACKUP_NAME}' ended with phase: ${PHASE}"
      kubectl -n velero describe backup "${BACKUP_NAME}" | tail -n 25
      exit 1
      ;;
    *)
      echo "  Status: ${PHASE:-Pending}..."
      sleep 3
      ;;
  esac
done

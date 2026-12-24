#!/usr/bin/env bash
# Creates random passwords once and keeps them out of git. Existing values are never changed.
#   secrets.sh infra  -> infra/terraform.tfvars (MinIO, Grafana), ignored by git
#   secrets.sh db     -> Kubernetes Secrets with database credentials
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077

TFVARS=infra/terraform.tfvars

random() { od -An -N20 -tx1 /dev/urandom | tr -d ' \n'; }

infra() {
  touch "${TFVARS}"
  chmod 600 "${TFVARS}"
  local name
  for name in minio_root_password grafana_admin_password; do
    if ! grep -Eq "^${name} *=" "${TFVARS}"; then
      echo "${name} = \"$(random)\"" >>"${TFVARS}"
      echo "Generated ${name} in ${TFVARS}"
    fi
  done
}

# db_secret <namespace> <secret> <postgres service> <user and database>
db_secret() {
  local ns=$1 secret=$2 host=$3 user=$4 password
  kubectl get ns "${ns}" >/dev/null 2>&1 || kubectl create ns "${ns}"
  if kubectl -n "${ns}" get secret "${secret}" >/dev/null 2>&1; then
    echo "Secret ${ns}/${secret} already exists"
    return
  fi
  password=$(random)
  # stdin keeps the password out of the process list
  kubectl create -f - <<YAML
apiVersion: v1
kind: Secret
metadata:
  name: ${secret}
  namespace: ${ns}
type: Opaque
stringData:
  POSTGRES_DB: "${user}"
  POSTGRES_USER: "${user}"
  POSTGRES_PASSWORD: "${password}"
  DATABASE_URL: "postgresql+psycopg://${user}:${password}@${host}:5432/${user}"
YAML
}

case "${1:-}" in
  infra) infra ;;
  db)
    db_secret app aegis-db aegis-postgres aegis
    db_secret shop shop-db shop-postgres shop
    ;;
  *)
    echo "Usage: $0 infra|db" >&2
    exit 2
    ;;
esac

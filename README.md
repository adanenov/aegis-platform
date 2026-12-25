# Aegis Platform

[![CI/CD — DevSecOps, Build & GitOps Deploy](https://github.com/adanenov/aegis-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/adanenov/aegis-platform/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**Aegis Platform** is a self-contained, cloud-native **Internal Developer Platform (IDP)** implementing end-to-end Infrastructure as Code (IaC), DevSecOps CI/CD, GitOps progressive delivery with automated Canary rollback, full-stack observability, and S3-backed Disaster Recovery (DR).

---

## Architecture

```mermaid
flowchart LR
    Dev["Engineer (Git Push)"] --> GH["GitHub Repository"]
    GH --> CI["GitHub Actions DevSecOps\n(Ruff · Pytest · Helm Lint · Trivy IaC/Image)"]
    CI --> Reg["GHCR\n(Container Registry)"]
    CI -->|"GitOps Tag Commit"| GH

    subgraph Cluster["Kubernetes Cluster (k3s / k3d — 1 Server + 2 Agents · OpenTofu IaC)"]
        Ingress["Traefik Ingress\n(*.aegis.localhost)"]
        Argo["ArgoCD + Argo Rollouts\n(GitOps & Canary Auto-Rollback)"]
        Portal["Aegis Control Portal & Service\n(FastAPI · HPA 2→5 · PDB · RBAC)"]
        PG["PostgreSQL 16\n(PVC 1Gi · NetworkPolicy)"]
        Obs["Prometheus + Grafana + Alertmanager"]
        Vel["Velero\n(Scheduled & On-Demand DR)"]
    end

    MinIO["MinIO S3 Storage\n(velero-backups)"]

    GH -.->|"Auto-Sync & Self-Heal"| Argo
    Reg -.->|"Pull Image"| Portal
    Ingress --> Portal
    Ingress --> Argo
    Ingress --> Obs
    Argo --> Portal
    Portal --> PG
    Portal -->|"ServiceMonitor /metrics"| Obs
    Obs -.->|"5xx >= 5% → Auto-Rollback"| Argo
    Portal -.->|"Read-Only K8s RBAC"| Vel
    Vel -->|"FS / PVC Backup & Restore"| MinIO
```

---

## Key Platform Capabilities

- **Infrastructure as Code (`infra/`):** One-command reproducible cluster provisioning with **OpenTofu**, 3-node **k3d (k3s)**, **MinIO S3**, **Traefik Ingress**, **ArgoCD**, **Argo Rollouts**, **kube-prometheus-stack**, and **Velero**.
- **DevSecOps CI/CD (`.github/workflows/ci.yml`):** Automated linting (`ruff`), unit testing (`pytest`), Helm validation, **Trivy** secret/IaC/container vulnerability scanning, **GHCR** publishing, and automated GitOps promotion.
- **Progressive Delivery & Auto-Rollback (`gitops/`):** **ArgoCD** (`autoSync`, `selfHeal`) + **Argo Rollouts** Canary analysis querying Prometheus 5xx error rates with automatic rollback when error rate >= 5%.
- **Application Onboarding (`gitops/charts/app/`, `gitops/tenants.yaml`):** One short `values.yaml` in [aegis-apps](https://github.com/adanenov/aegis-apps) deploys a third-party image with canary and auto-rollback, network isolation, quotas, optional PostgreSQL and backups. An ArgoCD `AppProject` limits these apps to `app-*` namespaces.
- **Kubernetes Hardening (`gitops/charts/aegis-app/`):** `HorizontalPodAutoscaler` (2–5 replicas), `PodDisruptionBudget`, PostgreSQL `NetworkPolicy`, least-privilege read-only `RBAC`, `SecurityContext` (`runAsNonRoot`, `readOnlyRootFilesystem`, dropped capabilities), and fast node failover (`tolerationSeconds: 30`).
- **Live Control Portal (`app/`):** Unified Internal Developer Portal pulling real-time Prometheus SLA metrics, active alerts, Velero backup inventory, and Argo Rollouts Canary history directly from Kubernetes API.
- **Disaster Recovery & Chaos Testing (`dr/`, `experiments/`):** Automated S3 backups (`Velero → MinIO`), full namespace + PostgreSQL PVC restore with RTO measurement, `k6` load testing, and reproducible Chaos tests.

---

## Platform Endpoints (Traefik Ingress — No `port-forward` Required)

| Component | URL | Purpose |
|---|---|---|
| **Aegis Control Portal** | `http://aegis.localhost:8080` | Unified IDP, live cluster/SRE telemetry & incident tracker |
| **ArgoCD** | `http://argocd.aegis.localhost:8080` | GitOps sync status, resource tree & rollout history |
| **Grafana** | `http://grafana.aegis.localhost:8080` | Provisioned dashboards (RPS, 5xx, P95 latency, CPU/RAM) |
| **Prometheus** | `http://prometheus.aegis.localhost:8080` | PromQL metrics engine & alerting rules |
| **MinIO S3 Console** | `http://s3.aegis.localhost:9001` | Object storage console (`velero-backups` bucket) |

---

## Quick Start

```bash
# 1. Verify required CLI tools (docker, kubectl, helm, k3d, tofu, trivy, k6)
make check-tools

# 2. Provision 3-node cluster, MinIO S3, and platform stack via OpenTofu
make infra-up

# 3. Bootstrap GitOps application in ArgoCD
make gitops-bootstrap

# 4. Apply Prometheus alert rules, Grafana dashboard, and Velero backup schedule
make obs-apply

# 5. View direct Ingress URLs and credentials helper
make portal-urls
```

### Operations & Resilience Verification

```bash
make backup          # Trigger on-demand Velero backup (manifests + PostgreSQL PVC)
make restore         # Perform full Disaster Recovery restore with measured RTO
make load-test       # Run k6 HTTP load test against the service
make chaos-rollback  # Inject 5xx canary faults and verify Argo Rollouts auto-rollback
make chaos-node      # Isolate a worker node under k6 load and verify cluster recovery
```

---

## Repository Layout

```text
aegis-platform/
├── .github/workflows/  # DevSecOps CI/CD pipeline (lint, test, Trivy, GHCR, GitOps)
├── app/                # FastAPI service, live RBAC portal UI, pytest suite, Dockerfile
├── infra/              # OpenTofu IaC (k3d cluster, MinIO S3, Helm stack, Ingress)
├── gitops/             # Helm chart (Rollout, HPA, PDB, NetworkPolicy, RBAC) & ArgoCD App
├── monitoring/         # PrometheusRule alerts, Grafana dashboard ConfigMap, Alertmanager template
├── dr/                 # Velero backup schedule & automated backup/restore scripts
├── experiments/        # k6 load tests and reproducible Chaos Engineering scripts
├── docs/               # Benchmarks, architecture walkthrough & operational documentation
└── Makefile            # Unified platform operations CLI
```

See [docs/HOW-IT-WORKS.md](./docs/HOW-IT-WORKS.md) and [docs/experiments-report.md](./docs/experiments-report.md) for architecture details and measured SRE/DORA benchmarks.

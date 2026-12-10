# GitOps platform sample — `service-desk-lite` on Argo CD

[![ci](https://github.com/fawzybasily/gitops-platform-argocd/actions/workflows/ci.yaml/badge.svg)](https://github.com/fawzybasily/gitops-platform-argocd/actions/workflows/ci.yaml)

> Part of my platform portfolio:
> [ansible-edge-fleet](https://github.com/fawzybasily/ansible-edge-fleet) ·
> **gitops-platform-argocd** ·
> [netbox-network-as-code](https://github.com/fawzybasily/netbox-network-as-code)

A small, self-contained example of how I run internal services on Kubernetes
with GitOps: three environments (dev → staging → prod), Argo CD app-of-apps,
Kustomize overlays, Sealed Secrets, a CI pipeline that only ever writes to
Git, and promotion by pull request.

Everything is fictional (*Acme Plastics GmbH*, `acme.example`, `lab.test`)
and runs locally on [k3d](https://k3d.io) — no company network needed.

## Problem

An internal IT team runs a handful of first-party web services next to
third-party tools. Before GitOps, deployments were `kubectl apply` / `helm
upgrade` from someone's laptop:

- nobody could say exactly **what version runs where**,
- staging and prod **drifted** apart through hot-fixes,
- the CI system needed **cluster-admin credentials** to deploy,
- secrets lived in wikis and shell histories.

## Architecture

- **Git is the single source of truth.** Each cluster runs Argo CD, which
  pulls its desired state from this repo. CI has *no* cluster credentials.
- **App-of-apps:** one `root` Application per cluster points at
  `argocd/clusters/<env>/`, which lists that cluster's child Applications
  (platform add-ons, the app, monitoring).
- **Kustomize base + overlays:** `deploy/base` is environment-agnostic;
  `deploy/overlays/{dev,staging,prod}` set namespace, image tag, ingress host,
  replicas and secrets.
- **Image tags are the promotion unit.** CI bumps the tag in the *dev*
  overlay; staging/prod change only via a reviewed PR.
- **Secrets:** Sealed Secrets (encrypted per cluster, safe to commit). An
  External Secrets example is in `deploy/examples/` for comparison. Dev uses a
  generated Secret with `CHANGE_ME` values so it runs with zero setup.

```mermaid
flowchart LR
    dev[Developer] -->|git push| main[(Git: main)]

    subgraph CI [GitHub Actions]
      t[pytest<br/>SQLite + Postgres] --> b[docker build<br/>target runtime]
      b --> p[push ghcr.io/fawzybasily/<br/>service-desk-lite:sha-xxxxxxx]
      p --> u[kustomize edit set image<br/>deploy/overlays/dev]
    end

    main --> t
    u -->|commit| main

    subgraph promote [Promotion]
      wf[workflow_dispatch<br/>promote.yaml] --> pr[Pull request<br/>overlays/staging or prod]
      pr -->|review + merge| main
    end

    main -.->|pull| adev[Argo CD<br/>k3d-acme-dev]
    main -.->|pull| astg[Argo CD<br/>k3d-acme-staging]
    main -.->|pull| aprd[Argo CD<br/>k3d-acme-prod]

    p -.->|image pull| adev
    p -.->|image pull| astg
    p -.->|image pull| aprd
```

```mermaid
flowchart TB
    root["root (app-of-apps)<br/>argocd/clusters/&lt;env&gt;"] --> ss[sealed-secrets<br/>Helm chart, wave 0]
    root --> kps[kube-prometheus-stack<br/>Helm + values from Git]
    root --> mx[monitoring-extras<br/>ServiceMonitor, alert, dashboard]
    root --> sd[service-desk-lite<br/>deploy/overlays/&lt;env&gt;, wave 10]
    sd --> app[Deployment + Service + Ingress]
    sd --> db[(PostgreSQL StatefulSet)]
    sd --> sec[SealedSecret → Secret]
```

### Repository layout

```
.
├── apps/service-desk-lite/        FastAPI + PostgreSQL app (~300 lines), tests, Dockerfile
├── deploy/
│   ├── base/                      Deployment, Service, Ingress, Postgres
│   ├── overlays/{dev,staging,prod}
│   └── examples/external-secret.yaml
├── argocd/
│   ├── root-app.yaml              app-of-apps root (templated per cluster)
│   ├── clusters/{dev,staging,prod}/  child Applications per cluster
│   └── applications/{platform,monitoring}/  shared child Applications
├── monitoring/                    kube-prometheus-stack values, dashboard, alert rule
├── scripts/                       create-clusters.sh, seal-secrets.sh, delete-clusters.sh
└── .github/workflows/             ci.yaml, promote.yaml
```

| Environment | k3d cluster | Ingress | Host | Sync policy |
|---|---|---|---|---|
| dev | `acme-dev` | `localhost:8081` | `desk.dev.lab.test` | auto, prune |
| staging | `acme-staging` | `localhost:8082` | `desk.staging.lab.test` | auto, prune |
| prod | `acme-prod` | `localhost:8083` | `desk.acme.example` | auto, **no** prune, 2 replicas, PDB |

## The app: `service-desk-lite`

A deliberately small FastAPI service (tickets, service status, outage banner):

| Endpoint | Purpose |
|---|---|
| `GET /` | read-only status page with outage banner |
| `GET/POST /api/tickets`, `PATCH /api/tickets/{id}` | tickets |
| `GET /api/services`, `PUT /api/services/{name}` 🔒 | business service status |
| `GET /api/banner`, `PUT /api/banner` 🔒 | outage banner |
| `GET /healthz`, `/readyz` | liveness / readiness (DB ping) |
| `GET /metrics/` | Prometheus metrics |

🔒 = requires header `X-Admin-Token` (from the Secret).
Sample data: `apps/service-desk-lite/data/seed-services.json` is loaded on first start.

## How to run locally

### 1. Only the app (Docker Compose, 1 minute)

```bash
cd apps/service-desk-lite
docker compose up --build
curl localhost:8000/api/services
curl -X PUT localhost:8000/api/banner -H 'X-Admin-Token: CHANGE_ME' \
     -H 'Content-Type: application/json' -d '{"message":"VPN outage at site-south","active":true}'
open http://localhost:8000/          # banner is shown
```

Tests:

```bash
docker build --target test -t sdl-test apps/service-desk-lite && docker run --rm sdl-test
```

### 2. Full GitOps flow on k3d

Prerequisites: Docker, [k3d](https://k3d.io) v5, `kubectl`; for staging/prod
also [`kubeseal`](https://github.com/bitnami-labs/sealed-secrets).

1. **Fork this repo** (Argo CD needs a repo it can pull from and you can push
   to) and point the Applications at your fork:
   ```bash
   grep -rl 'fawzybasily/gitops-platform-argocd' argocd | xargs sed -i 's#fawzybasily/gitops-platform-argocd#<you>/<repo>#'
   ```
2. **Create clusters** (builds the image locally and imports it, so nothing
   has to be in GHCR yet):
   ```bash
   scripts/create-clusters.sh dev          # or: no argument = dev staging prod
   ```
3. **Watch Argo CD sync:**
   ```bash
   kubectl --context k3d-acme-dev -n argocd get applications -w
   curl -H 'Host: desk.dev.lab.test' http://localhost:8081/api/services
   ```
4. **Staging / prod secrets:** once the sealed-secrets controller is running
   in the cluster, generate the real SealedSecret and commit it:
   ```bash
   scripts/create-clusters.sh staging
   scripts/seal-secrets.sh staging && git add deploy/overlays/staging && git commit -m "seal staging" && git push
   ```
5. **Monitoring (dev/prod):** Grafana at `http://localhost:8081` with header
   `Host: grafana.dev.lab.test` (user `admin`, password `CHANGE_ME`), dashboard
   *Service Desk Lite*.
6. Clean up: `scripts/delete-clusters.sh`.

### 3. CI/CD on GitHub

- Push a change under `apps/service-desk-lite/` → `ci.yaml` runs tests, pushes
  `ghcr.io/fawzybasily/service-desk-lite:sha-<short>` and commits the new tag
  to `deploy/overlays/dev`. Argo CD in dev rolls it out.
- *Actions → promote → target: staging* opens a PR copying dev's tag to
  staging. Same for `prod` (copies staging's tag). `CODEOWNERS` requires a
  review for prod.
- Make the GHCR package public (or add an `imagePullSecret`) so the k3d
  clusters can pull CI-built tags.

## What this shows

- **GitOps end-to-end:** pull-based deployments, no cluster credentials in CI,
  every change auditable as a Git commit, drift auto-healed by Argo CD.
- **App-of-apps & sync waves:** controller (sealed-secrets) before workloads;
  platform add-ons and apps managed the same way.
- **Environment promotion by PR:** immutable `sha-` tags, same artifact moves
  dev → staging → prod; prod has stricter sync (no auto-prune, PDB, 2 replicas).
- **Secrets hygiene:** encrypted-at-rest in Git (Sealed Secrets), External
  Secrets alternative, plaintext ignored by `.gitignore`, test-only dummies.
- **Production-minded container:** multi-stage build (tests never ship),
  non-root, read-only root FS, dropped capabilities, probes, resource limits.
- **Safe tests:** the suite refuses to run against a non-local database.
- **Observability as code:** Helm values, ServiceMonitor, PrometheusRule and a
  Grafana dashboard all delivered through the same GitOps flow.

### Simplifications vs. a real platform

Single-instance Postgres (real: operator such as CloudNativePG + backups),
`create_all` instead of Alembic migrations, one admin token instead of
OIDC/SSO, local k3d instead of a managed or bare-metal cluster.

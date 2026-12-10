#!/usr/bin/env bash
# Create local k3d clusters (one per environment), install Argo CD and hand
# each cluster over to its app-of-apps root.
#
#   scripts/create-clusters.sh              # dev, staging, prod
#   scripts/create-clusters.sh dev          # only dev
#   SKIP_IMAGE=1 scripts/create-clusters.sh # don't build/import the local image
#
# Needs: docker, k3d (v5+), kubectl.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENVS=("${@:-dev staging prod}")
read -r -a ENVS <<< "${ENVS[*]}"
ARGOCD_VERSION="${ARGOCD_VERSION:-stable}"
IMAGE="ghcr.io/fawzybasily/service-desk-lite"

declare -A HTTP_PORT=([dev]=8081 [staging]=8082 [prod]=8083)

for tool in docker k3d kubectl; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done

if [[ -z "${SKIP_IMAGE:-}" ]]; then
  echo ">> building $IMAGE (tags dev-local, 0.1.0)"
  docker build --target runtime -t "$IMAGE:dev-local" -t "$IMAGE:0.1.0" "$ROOT/apps/service-desk-lite"
fi

for env in "${ENVS[@]}"; do
  name="acme-$env"
  port="${HTTP_PORT[$env]:?unknown env $env}"
  ctx="k3d-$name"

  if k3d cluster list "$name" >/dev/null 2>&1; then
    echo ">> cluster $name exists, skipping create"
  else
    echo ">> creating cluster $name (ingress on localhost:$port)"
    k3d cluster create "$name" \
      --servers 1 --agents 1 \
      --port "$port:80@loadbalancer" \
      --k3s-node-label "env=$env@agent:0" \
      --wait
  fi

  if [[ -z "${SKIP_IMAGE:-}" ]]; then
    # Local image: lets the stack run before CI has pushed anything to GHCR.
    k3d image import -c "$name" "$IMAGE:dev-local" "$IMAGE:0.1.0"
  fi

  echo ">> installing Argo CD ($ARGOCD_VERSION) into $ctx"
  kubectl --context "$ctx" create namespace argocd --dry-run=client -o yaml | kubectl --context "$ctx" apply -f -
  kubectl --context "$ctx" apply -n argocd --server-side --force-conflicts \
    -f "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/install.yaml"
  kubectl --context "$ctx" -n argocd rollout status deploy/argocd-repo-server --timeout=300s

  echo ">> bootstrapping root app for $env"
  sed "s/__ENV__/$env/" "$ROOT/argocd/root-app.yaml" | kubectl --context "$ctx" apply -f -
done

cat <<MSG

Done. Next steps:
  kubectl --context k3d-acme-dev -n argocd get applications
  curl -H 'Host: desk.dev.lab.test' http://localhost:8081/healthz
  # Argo CD UI:   kubectl --context k3d-acme-dev -n argocd port-forward svc/argocd-server 8080:443
  # admin pass:   kubectl --context k3d-acme-dev -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
  # staging/prod: run scripts/seal-secrets.sh <env>, commit, push.
MSG

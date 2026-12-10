#!/usr/bin/env bash
# Generate the SealedSecret for staging or prod with fresh random values.
# The plaintext only exists in this shell's memory; only ciphertext is written.
#
#   scripts/seal-secrets.sh staging
#
# Needs: kubectl, kubeseal, openssl and a running sealed-secrets controller
# in the target cluster (installed by Argo CD from argocd/applications/).
set -euo pipefail

env="${1:?usage: $0 staging|prod}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ctx="k3d-acme-$env"
out="$ROOT/deploy/overlays/$env/service-desk-secrets.sealed.yaml"

db_pass="$(openssl rand -hex 24)"
admin_token="$(openssl rand -hex 32)"

kubectl create secret generic service-desk-secrets \
  --namespace service-desk \
  --from-literal=POSTGRES_PASSWORD="$db_pass" \
  --from-literal=DATABASE_URL="postgresql://servicedesk:${db_pass}@service-desk-db:5432/servicedesk" \
  --from-literal=ADMIN_TOKEN="$admin_token" \
  --dry-run=client -o yaml \
| kubeseal --context "$ctx" \
    --controller-name sealed-secrets-controller --controller-namespace kube-system \
    --format yaml > "$out"

echo "wrote $out - commit and push it; Argo CD will sync it."
echo "Note: the admin token is not shown. Read it from the cluster if needed:"
echo "  kubectl --context $ctx -n service-desk get secret service-desk-secrets -o jsonpath='{.data.ADMIN_TOKEN}' | base64 -d"

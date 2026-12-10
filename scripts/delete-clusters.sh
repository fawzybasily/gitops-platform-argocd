#!/usr/bin/env bash
set -euo pipefail
for env in "${@:-dev staging prod}"; do
  for e in $env; do k3d cluster delete "acme-$e" || true; done
done

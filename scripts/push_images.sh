#!/usr/bin/env bash
set -euo pipefail
TAG="${1:?tag required}"
REGISTRY="${2:-localhost:5000}"

for svc in gateway data orchestrator scouts tools kb analyst ideation validators scorer verdict critic agentops ui; do
  docker push "${REGISTRY}/idea-${svc}:${TAG}"
done

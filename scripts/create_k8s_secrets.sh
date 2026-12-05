#!/usr/bin/env bash
set -euo pipefail
NAMESPACE="${1:-idea-validator}"
: "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in the environment}"
: "${JWT_SECRET:?Set JWT_SECRET in the environment}"

kubectl create secret generic app-secrets \
  --namespace "$NAMESPACE" \
  --from-literal="POSTGRES_PASSWORD=$POSTGRES_PASSWORD" \
  --from-literal="POSTGRES_DSN=postgresql://postgres:${POSTGRES_PASSWORD}@postgres:5432/ideavalidator" \
  --from-literal="JWT_SECRET=$JWT_SECRET" \
  --from-literal="HOSTED_LLM_API_KEY=${HOSTED_LLM_API_KEY:-}" \
  --from-literal="GITHUB_TOKEN=${GITHUB_TOKEN:-}" \
  --from-literal="PRODUCTHUNT_TOKEN=${PRODUCTHUNT_TOKEN:-}" \
  --dry-run=client -o yaml | kubectl apply -f -
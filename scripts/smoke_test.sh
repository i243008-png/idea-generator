#!/usr/bin/env bash
set -euo pipefail
NS="${1:-idea-validator}"

kubectl get pods -n "$NS"
kubectl exec -n "$NS" deploy/gateway -- python -c "import httpx; r=httpx.get('http://localhost:8000/ready'); r.raise_for_status(); print(r.json())"
kubectl exec -n "$NS" deploy/verdict -- python -c "import httpx; r=httpx.get('http://localhost:8000/ready'); r.raise_for_status(); print(r.json())"
echo "Smoke test passed."

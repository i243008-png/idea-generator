#!/usr/bin/env bash
set -euo pipefail
NAMESPACE="${1:-idea-validator}"
: "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in the environment}"
: "${JWT_SECRET:?Set JWT_SECRET in the environment}"

export K8S_NAMESPACE="$NAMESPACE"
python3 - <<'PY' | kubectl apply -f -
import base64
import os
from urllib.parse import quote

namespace = os.environ["K8S_NAMESPACE"]
password = os.environ["POSTGRES_PASSWORD"]
secret_data = {
    "POSTGRES_PASSWORD": password,
    "POSTGRES_DSN": f"postgresql://postgres:{quote(password, safe='')}@postgres:5432/ideavalidator",
    "JWT_SECRET": os.environ["JWT_SECRET"],
    "HOSTED_LLM_API_KEY": os.getenv("HOSTED_LLM_API_KEY", ""),
    "GITHUB_TOKEN": os.getenv("GITHUB_TOKEN", ""),
    "PRODUCTHUNT_TOKEN": os.getenv("PRODUCTHUNT_TOKEN", ""),
}

print("apiVersion: v1")
print("kind: Secret")
print("metadata:")
print("  name: app-secrets")
print(f"  namespace: {namespace}")
print("type: Opaque")
print("data:")
for key, value in secret_data.items():
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    print(f"  {key}: {encoded}")
PY

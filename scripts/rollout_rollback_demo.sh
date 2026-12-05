#!/usr/bin/env bash
# Run only against a disposable cluster after reviewing the target deployment.
set -euo pipefail
NAMESPACE="${1:-idea-validator}"
DEPLOYMENT="${2:?Usage: rollout_rollback_demo.sh NAMESPACE DEPLOYMENT CONTAINER NEW_IMAGE}"
CONTAINER="${3:?Container name required}"
NEW_IMAGE="${4:?New image reference required}"

kubectl rollout history "deployment/$DEPLOYMENT" -n "$NAMESPACE"
kubectl set image "deployment/$DEPLOYMENT" "$CONTAINER=$NEW_IMAGE" -n "$NAMESPACE"
kubectl rollout status "deployment/$DEPLOYMENT" -n "$NAMESPACE" --timeout=180s
kubectl rollout undo "deployment/$DEPLOYMENT" -n "$NAMESPACE"
kubectl rollout status "deployment/$DEPLOYMENT" -n "$NAMESPACE" --timeout=180s

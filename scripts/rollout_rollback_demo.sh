#!/usr/bin/env bash
# Run only against a disposable cluster after reviewing the target deployment.
set -euo pipefail
NAMESPACE="${1:-idea-validator}"
DEPLOYMENT="${2:?Usage: rollout_rollback_demo.sh NAMESPACE DEPLOYMENT CONTAINER NEW_IMAGE [CRONJOB ...]}"
CONTAINER="${3:?Container name required}"
NEW_IMAGE="${4:?New image reference required}"
shift 4
CRONJOBS=("$@")

kubectl rollout history "deployment/$DEPLOYMENT" -n "$NAMESPACE"
kubectl set image "deployment/$DEPLOYMENT" "$CONTAINER=$NEW_IMAGE" -n "$NAMESPACE"
kubectl rollout status "deployment/$DEPLOYMENT" -n "$NAMESPACE" --timeout=180s
kubectl rollout undo "deployment/$DEPLOYMENT" -n "$NAMESPACE"
kubectl rollout status "deployment/$DEPLOYMENT" -n "$NAMESPACE" --timeout=180s

# CronJobs have no rollout history/status commands. Save each scheduled job's
# current image, update it, verify the pod template, then restore and verify it.
for cronjob in "${CRONJOBS[@]}"; do
  old_image="$(kubectl get "cronjob/$cronjob" -n "$NAMESPACE" \
    -o "jsonpath={.spec.jobTemplate.spec.template.spec.containers[?(@.name==\"$CONTAINER\")].image}")"
  if [[ -z "$old_image" ]]; then
    echo "Container '$CONTAINER' not found in CronJob '$cronjob'." >&2
    exit 1
  fi
  kubectl set image "cronjob/$cronjob" "$CONTAINER=$NEW_IMAGE" -n "$NAMESPACE"
  updated_image="$(kubectl get "cronjob/$cronjob" -n "$NAMESPACE" \
    -o "jsonpath={.spec.jobTemplate.spec.template.spec.containers[?(@.name==\"$CONTAINER\")].image}")"
  [[ "$updated_image" == "$NEW_IMAGE" ]] || { echo "CronJob update verification failed: $cronjob" >&2; exit 1; }
  kubectl set image "cronjob/$cronjob" "$CONTAINER=$old_image" -n "$NAMESPACE"
  restored_image="$(kubectl get "cronjob/$cronjob" -n "$NAMESPACE" \
    -o "jsonpath={.spec.jobTemplate.spec.template.spec.containers[?(@.name==\"$CONTAINER\")].image}")"
  [[ "$restored_image" == "$old_image" ]] || { echo "CronJob rollback verification failed: $cronjob" >&2; exit 1; }
done

#!/usr/bin/env bash
set -euo pipefail
NS="${1:-idea-validator}"

kubectl wait --for=condition=complete job/eval-harness -n "$NS" --timeout=180s
kubectl logs job/eval-harness -n "$NS"
python3 -c '
import json, sys
report = json.load(open("eval/results/eval_report.json"))
acc = report["after_tuning"]["accuracy"]
false_go = report["after_tuning"]["false_go_on_human_nogo"]
assert acc >= 0.85, f"Accuracy {acc} below baseline"
assert false_go == 0, f"False GO count {false_go} > 0"
print(f"Nightly eval passed: accuracy={acc}, false_go={false_go}")
'

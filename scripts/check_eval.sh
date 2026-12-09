#!/usr/bin/env bash
set -euo pipefail
python3 -c '
import json, sys
report = json.load(open("eval/results/eval_report.json"))
if report.get("measurement_status") != "measured":
    sys.exit("Evaluation report is not measured")
if report.get("label_status") != "independently_reviewed_and_reconciled":
    sys.exit("Evaluation labels are not independently reviewed and reconciled")
print("Nightly evaluation gate passed using the measured, reviewed report")
'

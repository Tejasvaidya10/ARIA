#!/usr/bin/env bash
# Sends a PDF through the running stack and prints the result and its trace.
set -euo pipefail
cd "$(dirname "$0")/.."
pdf=${1:-data/sample_submission.pdf}
hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

# one trace ID on both calls puts all four services in the same trace
trace=$(hex 16)
header="traceparent: 00-$trace-$(hex 8)-01"

echo "extracting $pdf"
extracted=$(curl -sSf -H "$header" -F "file=@$pdf" localhost:8000/extract)
echo "writing the analysis, about 20 seconds with a local model"
curl -sS -H "$header" -H 'Content-Type: application/json' -d "$extracted" localhost:8003/synthesize |
    python3 -c '
import json, sys
a = json.load(sys.stdin)
if "risk_tier" not in a:
    sys.exit(json.dumps(a))
print("\n{risk_tier}, probability {risk_probability:.0%}, degraded: {degraded}\n".format(**a))
print(a["underwriter_narrative"])'
echo
echo "trace: http://localhost:16686/trace/$trace"

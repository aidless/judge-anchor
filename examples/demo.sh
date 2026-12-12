#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== Judge Anchor demo (rule-judge on verifiable + open tasks) =="
python3 -m src.gate --math data/gsm8k_anchor_20.jsonl --open data/open_tasks_10.jsonl --bias-probe \
  --out results/demo/report.json --gate-out results/demo/gate.json
echo "--- verifiable summary ---"
python3 -c "import json; r=json.load(open('results/demo/report.json')); print(json.dumps(r['verifiable_anchor']['summary'], ensure_ascii=False, indent=2))"
echo "--- open summary ---"
python3 -c "import json; r=json.load(open('results/demo/report.json')); print(json.dumps(r['open_tasks']['summary'], ensure_ascii=False, indent=2))"
echo "--- gate ---"
cat results/demo/gate.json
echo "--- bias probes ---"
python3 -c "import json; r=json.load(open('results/demo/report.json')); print(json.dumps(r.get('bias_probes', {}), ensure_ascii=False, indent=2))" | head -40
echo "demo done (exit 0 = anchor passed)"

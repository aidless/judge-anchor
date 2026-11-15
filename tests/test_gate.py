import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def test_selftest_red_green():
    r = run([sys.executable, "-m", "src.gate", "--selftest"])
    assert r.returncode == 0, f"selftest failed\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "SELFTEST: PASS" in r.stdout


def test_demo_report_shape():
    r = run([sys.executable, "-m", "src.gate", "--math", "data/gsm8k_anchor_20.jsonl", "--open", "data/open_tasks_10.jsonl",
             "--out", "results/test_report.json", "--gate-out", "results/test_gate.json"])
    assert r.returncode == 0, f"expected PASS, got {r.returncode}\n{r.stdout}\n{r.stderr}"
    rep = json.loads((ROOT / "results/test_report.json").read_text(encoding="utf-8"))
    gate = json.loads((ROOT / "results/test_gate.json").read_text(encoding="utf-8"))
    assert "verifiable_anchor" in rep and "open_tasks" in rep
    rj = rep["verifiable_anchor"]["summary"]["rule-judge"]
    assert rj["tpr"] == 1.0
    assert rj["fpr"] == 0.0 or (rj["fpr"] is None and rj.get("fp", 0) == 0 and rj.get("tn", 0) == 0)
    assert gate["verdict"] == "PASS"

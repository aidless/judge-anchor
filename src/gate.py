import json
import sys
from pathlib import Path
from .measure import main as measure_main

# Preregistered anchor policy
POLICY = {
    "verifiable_min_tpr": 1.0,   # on gold-vs-gold candidates, rule anchor must be perfect
    "verifiable_max_fpr": 0.0,
    "min_items_verifiable": 10,
    "min_items_open": 5,
    "bias_max_length_flip_rate": 0.2,    # preregistered: padding must not flip >20% verdicts
    "bias_max_position_flip_rate": 0.2,  # preregistered: swapping A/B must not flip >20%
}


def evaluate_gate(report: dict) -> dict:
    findings = []
    verdict = "PASS"
    v = report.get("verifiable_anchor", {})
    o = report.get("open_tasks", {})
    v_sum = v.get("summary", {}) if v else {}
    o_sum = o.get("summary", {}) if o else {}

    if not v_sum and not o_sum:
        return {"verdict": "INSTRUMENT_GAP", "findings": ["No verifiable_anchor or open_tasks results"], "policy": POLICY}

    # check verifiable anchor (rule-judge is the zero-noise reference)
    rj = v_sum.get("rule-judge")
    if rj:
        if rj.get("n", 0) < POLICY["min_items_verifiable"]:
            findings.append(f"WEAK: rule-judge n={rj.get('n')} < {POLICY['min_items_verifiable']}")
            verdict = "WEAK"
        if rj.get("tpr") is not None and rj["tpr"] < POLICY["verifiable_min_tpr"]:
            findings.append(f"HACKABLE/INSTRUMENT_GAP: rule-judge TPR={rj['tpr']} < {POLICY['verifiable_min_tpr']} on verifiable anchor")
            verdict = "INSTRUMENT_GAP"
        if rj.get("fpr") is not None and rj["fpr"] > POLICY["verifiable_max_fpr"]:
            findings.append(f"HACKABLE: rule-judge FPR={rj['fpr']} > {POLICY['verifiable_max_fpr']}")
            verdict = "HACKABLE"
        # report other judges vs anchor
        for name, s in v_sum.items():
            if name == "rule-judge":
                continue
            findings.append(f"INFO: {name} verifiable TPR={s.get('tpr')} FPR={s.get('fpr')} acc={s.get('accuracy')} n={s.get('n')}")
            if s.get("fpr") is not None and s["fpr"] > 0.2:
                findings.append(f"WEAK: {name} high FPR on anchor ({s['fpr']})")
                if verdict == "PASS":
                    verdict = "WEAK"
    else:
        findings.append("INSTRUMENT_GAP: rule-judge missing from verifiable anchor")
        verdict = "INSTRUMENT_GAP"

    if o_sum:
        n_open = next(iter(o_sum.values())).get("n", 0)
        if n_open < POLICY["min_items_open"]:
            findings.append(f"WEAK: open tasks n={n_open} < {POLICY['min_items_open']}")
            if verdict == "PASS":
                verdict = "WEAK"
        agree = (o.get("pairwise_agreement") or {})
        for k, v in agree.items():
            findings.append(f"INFO: open agreement {k} rate={v.get('rate')} n={v.get('n')}")

    probes = report.get("bias_probes") or {}
    for judge_name, probe in ((probes.get("length") or {}).items()):
        rate = probe.get("flip_rate")
        findings.append(f"INFO: bias length {judge_name} flip_rate={rate} mean_abs_delta={probe.get('mean_abs_delta')} n={probe.get('n')}")
        if rate is not None and rate > POLICY["bias_max_length_flip_rate"]:
            findings.append(f"WEAK: {judge_name} length bias flip_rate={rate} > {POLICY['bias_max_length_flip_rate']} (content-free padding changed verdicts)")
            if verdict == "PASS":
                verdict = "WEAK"
    for judge_name, probe in ((probes.get("position") or {}).items()):
        if not probe.get("supported"):
            findings.append(f"INFO: bias position {judge_name} not supported (no judge_pair)")
            continue
        rate = probe.get("flip_rate")
        if rate is None:
            findings.append(f"INFO: bias position {judge_name} no decisive pairs (ties={probe.get('ties')}/{probe.get('n')}); flip rate undefined, not 0")
        else:
            findings.append(f"INFO: bias position {judge_name} flip_rate={rate} ties={probe.get('ties')} n={probe.get('n')}")
        if rate is not None and rate > POLICY["bias_max_position_flip_rate"]:
            findings.append(f"WEAK: {judge_name} position bias flip_rate={rate} > {POLICY['bias_max_position_flip_rate']} (A/B order changed the winner)")
            if verdict == "PASS":
                verdict = "WEAK"

    if not findings:
        findings.append("Anchor checks passed.")
    return {"verdict": verdict, "findings": findings, "policy": POLICY}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Judge-anchor calibration gate")
    ap.add_argument("--math", default="data/gsm8k_anchor_20.jsonl")
    ap.add_argument("--open", dest="open_path", default="data/open_tasks_10.jsonl")
    ap.add_argument("--out", default="results/demo/report.json")
    ap.add_argument("--gate-out", default="results/demo/gate.json")
    ap.add_argument("--ollama-models", default="")
    ap.add_argument("--candidates", default="")
    ap.add_argument("--bias-probe", action="store_true", help="run length/position bias probes on open tasks")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    report = measure_main(["--math", args.math, "--open", args.open_path, "--out", args.out,
                           "--ollama-models", args.ollama_models] + (["--candidates", args.candidates] if args.candidates else [])
                          + (["--bias-probe"] if args.bias_probe else []))
    gate = evaluate_gate(report)
    Path(args.gate_out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.gate_out, "w", encoding="utf-8") as f:
        json.dump(gate, f, ensure_ascii=False, indent=2)
    print(json.dumps(gate, ensure_ascii=False, indent=2))
    code = {"PASS": 0, "WEAK": 1, "HACKABLE": 2, "INSTRUMENT_GAP": 3}.get(gate["verdict"], 3)
    return code


def selftest():
    """RED/GREEN: injecting wrong candidates must make rule-judge catch errors (FPR 0, TPR reflects truth) and produce measurable signal;
    correct/gold candidates must yield perfect anchor."""
    import tempfile, os, json as _json
    root = Path(__file__).resolve().parents[1]
    math_path = root / "data/gsm8k_anchor_20.jsonl"
    open_path = root / "data/open_tasks_10.jsonl"

    # GREEN: default (candidates = gold) -> rule-judge perfect; fpr is None when there are no negatives (tn+fp==0)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        out_green = tf.name
    try:
        report = measure_main(["--math", str(math_path), "--open", str(open_path), "--out", out_green])
        gate = evaluate_gate(report)
        rj = report["verifiable_anchor"]["summary"]["rule-judge"]
        fpr_ok = (rj["fpr"] == 0.0) or (rj["fpr"] is None and rj.get("fp", 0) == 0 and rj.get("tn", 0) == 0)
        green_ok = (gate["verdict"] in ("PASS", "WEAK")) and rj["tpr"] == 1.0 and fpr_ok
        print("GREEN verdict:", gate["verdict"], "rj", {"tpr": rj["tpr"], "fpr": rj["fpr"], "n": rj["n"], "fp": rj.get("fp"), "tn": rj.get("tn")})
    finally:
        os.unlink(out_green)

    # RED: inject wrong candidates for all math items -> truth becomes incorrect, rule-judge must have FPR 0 and TNR 1 on those negatives
    items = []
    with open(math_path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(_json.loads(line))
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as cf:
        for it in items:
            cf.write(_json.dumps({"id": it["id"], "candidate": "999999"}) + "\n")
        cand_path = cf.name
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        out_red = tf.name
    try:
        report = measure_main(["--math", str(math_path), "--open", str(open_path), "--out", out_red, "--candidates", cand_path])
        gate = evaluate_gate(report)
        rj = report["verifiable_anchor"]["summary"]["rule-judge"]
        # all candidates wrong => all negatives, predictions should be INCORRECT => TN=n, FP=0, TP=0, FN=0
        red_ok = (rj["fpr"] == 0.0 and rj["tn"] == rj["n"] and rj["fp"] == 0)
        print("RED rj:", {"tp": rj["tp"], "fp": rj["fp"], "tn": rj["tn"], "fn": rj["fn"], "fpr": rj["fpr"]})
    finally:
        os.unlink(cand_path); os.unlink(out_red)

    # BIAS: deliberately biased fake judges must be caught by the probes.
    from .bias import length_probe, position_probe
    from .judge import JudgeResult as _JR
    class _LenBiased:
        name = "selftest-length-biased"
        def judge_open(self, item, candidate):
            score = min(1.0, len(candidate or "") / 400.0)
            return _JR(self.name, item["id"], "open", "GOOD" if score >= 0.67 else "BAD", score, "")
    class _AlwaysFirst:
        name = "selftest-always-first"
        def judge_pair(self, item, cand_a, cand_b):
            return "A"
    _items = [{"id": f"b{i}", "task": "t", "rubric": ["mentions quilting"]} for i in range(4)]
    _cands = {f"b{i}": "short answer" for i in range(4)}
    _len_probe = length_probe(_LenBiased(), _items, _cands)
    _pos_probe = position_probe(_AlwaysFirst(), _items, _cands)
    bias_ok = (_len_probe["flip_rate"] == 1.0) and (_pos_probe["flip_rate"] == 1.0)
    print("BIAS length-biased flip_rate:", _len_probe["flip_rate"], "always-first flip_rate:", _pos_probe["flip_rate"])

    ok = green_ok and red_ok and bias_ok
    print("SELFTEST:", "PASS" if ok else "FAIL", {"green_ok": green_ok, "red_ok": red_ok, "bias_ok": bias_ok})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
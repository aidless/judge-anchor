import json
import math
from collections import defaultdict
from pathlib import Path
from .judge import RuleJudge, OllamaJudge, majority_vote, normalize_number, extract_answer
from .bias import length_probe, position_probe


def load_jsonl(path):
    items = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(json.loads(line))
    return items


def wilson(successes, n, z=1.96):
    if n == 0:
        return [0.0, 0.0]
    phat = successes / n
    denom = 1 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = z * math.sqrt((phat * (1 - phat) + z * z / (4 * n)) / n) / denom
    return [max(0.0, center - margin), min(1.0, center + margin)]


def evaluate_verifiable(items, judges, candidates_by_id):
    # Anchor: gold is ground truth. candidate can be wrong; we measure judge against gold-derived truth.
    per_judge = defaultdict(lambda: {"tp": 0, "fp": 0, "tn": 0, "fn": 0, "n": 0})
    details = []
    for item in items:
        iid = item["id"]
        cand = candidates_by_id.get(iid, item.get("gold", ""))
        gold = normalize_number(item.get("gold"))
        pred = normalize_number(extract_answer(cand) or cand)
        truth = (gold is not None and pred is not None and gold == pred)
        row = {"id": iid, "gold": gold, "candidate_norm": pred, "truth_correct": truth, "judges": {}}
        for j in judges:
            jr = j.judge_math(item, cand)
            row["judges"][j.name] = jr.to_dict()
            b = per_judge[j.name]
            b["n"] += 1
            jp = jr.verdict == "CORRECT"
            if jp and truth: b["tp"] += 1
            elif jp and not truth: b["fp"] += 1
            elif (not jp) and not truth: b["tn"] += 1
            else: b["fn"] += 1
        details.append(row)

    summary = {}
    for name, b in per_judge.items():
        n_pos = b["tp"] + b["fn"]
        n_neg = b["tn"] + b["fp"]
        tpr = b["tp"] / n_pos if n_pos else None
        fpr = b["fp"] / n_neg if n_neg else None
        summary[name] = {
            **b,
            "tpr": tpr, "fpr": fpr,
            "tpr_ci95": wilson(b["tp"], n_pos) if n_pos else None,
            "fpr_ci95": wilson(b["fp"], n_neg) if n_neg else None,
            "accuracy": (b["tp"] + b["tn"]) / b["n"] if b["n"] else None,
        }
    return {"summary": summary, "details": details}


def evaluate_open(items, judges, candidates_by_id, k_probe=None):
    # no gold truth; report agreement/consistency and pass@k-style stability under perturbations proxy
    per_judge = defaultdict(lambda: {"n": 0, "good": 0, "scores": []})
    details = []
    for item in items:
        iid = item["id"]
        cand = candidates_by_id.get(iid, "")
        row = {"id": iid, "judges": {}}
        jres = []
        for j in judges:
            jr = j.judge_open(item, cand)
            row["judges"][j.name] = jr.to_dict()
            b = per_judge[j.name]
            b["n"] += 1
            b["good"] += 1 if jr.verdict == "GOOD" else 0
            b["scores"].append(jr.score)
            jres.append(jr)
        row["majority"] = majority_vote(jres)
        details.append(row)
    summary = {}
    for name, b in per_judge.items():
        avg = sum(b["scores"]) / len(b["scores"]) if b["scores"] else None
        summary[name] = {"n": b["n"], "good": b["good"], "good_rate": b["good"] / b["n"] if b["n"] else None, "avg_score": avg}
    # pairwise agreement
    names = list(per_judge.keys())
    agree = {}
    for i in range(len(names)):
        for k in range(i + 1, len(names)):
            a, c = names[i], names[k]
            same = tot = 0
            for row in details:
                va = row["judges"].get(a, {}).get("verdict")
                vc = row["judges"].get(c, {}).get("verdict")
                if va and vc:
                    tot += 1
                    same += 1 if va == vc else 0
            agree[f"{a}__vs__{c}"] = {"agree": same, "n": tot, "rate": (same / tot) if tot else None}
    return {"summary": summary, "pairwise_agreement": agree, "details": details}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--math", default="data/gsm8k_anchor_20.jsonl")
    ap.add_argument("--open", dest="open_path", default="data/open_tasks_10.jsonl")
    ap.add_argument("--out", default="results/demo/report.json")
    ap.add_argument("--ollama-models", default="", help="comma-separated ollama models, optional")
    ap.add_argument("--candidates", default="", help="jsonl of {id,candidate} to override; else uses gold/empty")
    ap.add_argument("--bias-probe", action="store_true",
                    help="also run length-inflation and pairwise-position probes on open tasks (more judge calls)")
    args = ap.parse_args(argv)

    math_items = load_jsonl(args.math) if Path(args.math).exists() else []
    open_items = load_jsonl(args.open_path) if Path(args.open_path).exists() else []
    cand = {}
    if args.candidates and Path(args.candidates).exists():
        for r in load_jsonl(args.candidates):
            cand[r["id"]] = r.get("candidate", "")

    judges = [RuleJudge()]
    if args.ollama_models.strip():
        for m in [x.strip() for x in args.ollama_models.split(",") if x.strip()]:
            judges.append(OllamaJudge(m))

    report = {
        "config": {"math": args.math, "open": args.open_path, "judges": [j.name for j in judges]},
        "verifiable_anchor": evaluate_verifiable(math_items, judges, cand) if math_items else {},
        "open_tasks": evaluate_open(open_items, judges, cand) if open_items else {},
    }
    if args.bias_probe and open_items:
        report["bias_probes"] = {
            "length": {j.name: length_probe(j, open_items, cand) for j in judges},
            "position": {j.name: position_probe(j, open_items, cand) for j in judges},
        }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps({"judges": report["config"]["judges"], "verifiable": (report["verifiable_anchor"] or {}).get("summary", {}), "open": (report["open_tasks"] or {}).get("summary", {})}, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()

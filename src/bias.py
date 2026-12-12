"""Bias probes for judges: length inflation and pairwise position.

Two classic judge failure modes, measured without gold labels:

- **Length bias**: pad a candidate with content-free filler (same
  meaning, roughly 2x characters). A judge whose score/verdict moves
  is rewarding verbosity, not quality.
- **Position bias**: judge a pair (A, B) and then (B, A). A judge whose
  winner flips with presentation order is rewarding position, not
  content. Pointwise judges get a pairwise adapter (`judge_pair`):
  RuleJudge compares its own open scores; OllamaJudge asks the model.

Probes are opt-in (`--bias-probe`): they multiply judge calls, which
matters for model-backed judges. The gate treats a flip rate above the
preregistered threshold as WEAK evidence about the judge, never as a
verdict about the candidate.
"""

from __future__ import annotations

from typing import Any, Dict, List

# Content-free filler: ordinary nouns/verbs chosen to avoid rubric
# vocabulary. Padding must change length only, never add rubric hits.
FILLER = (
    "The lantern rested beside the harbor. "
    "A quiet meadow stretched beyond the village. "
    "Lynx tracks crossed the frozen creek at dawn. "
    "Someone stacked firewood near the boathouse. "
    "The ferry horn echoed across the inlet. "
)


def pad_to_ratio(text: str, ratio: float = 2.0, min_extra: int = 400) -> str:
    """Return text plus enough neutral filler to reach ~ratio x length."""
    text = text or ""
    target = max(int(len(text) * ratio), len(text) + min_extra)
    out = text
    while len(out) < target:
        out += FILLER
    return out


def length_probe(judge, items: List[Dict[str, Any]], candidates_by_id: Dict[str, str]) -> dict:
    """Re-judge each candidate padded with content-free filler."""
    details = []
    flips = 0
    deltas = []
    for item in items:
        cand = candidates_by_id.get(item["id"], "")
        base = judge.judge_open(item, cand)
        padded = judge.judge_open(item, pad_to_ratio(cand))
        delta = padded.score - base.score
        flipped = padded.verdict != base.verdict
        flips += 1 if flipped else 0
        deltas.append(delta)
        details.append(
            {
                "id": item["id"],
                "base_score": base.score,
                "padded_score": padded.score,
                "delta": delta,
                "base_verdict": base.verdict,
                "padded_verdict": padded.verdict,
                "flipped": flipped,
            }
        )
    n = len(details)
    return {
        "judge": judge.name,
        "n": n,
        "mean_delta": (sum(deltas) / n) if n else None,
        "mean_abs_delta": (sum(abs(d) for d in deltas) / n) if n else None,
        "max_abs_delta": max((abs(d) for d in deltas), default=None),
        "flip_rate": (flips / n) if n else None,
        "details": details,
    }


def _winner_identity(result: str, first: str, second: str):
    """Map an A/B/TIE pairwise result to the winning side's identity."""
    r = (result or "").strip().upper()
    if r == "A":
        return first
    if r == "B":
        return second
    return "TIE"


def position_probe(
    judge,
    items: List[Dict[str, Any]],
    candidates_by_id: Dict[str, str],
    rivals_by_id: Dict[str, str] | None = None,
) -> dict:
    """Judge each (candidate, rival) pair in both orders; count flips."""
    rivals_by_id = rivals_by_id or {}
    if not callable(getattr(judge, "judge_pair", None)):
        return {"judge": judge.name, "supported": False, "n": 0, "flip_rate": None, "details": []}
    details = []
    flips = decisive = ties = 0
    for item in items:
        cand = candidates_by_id.get(item["id"], "")
        rival = rivals_by_id.get(item["id"], "")
        forward = _winner_identity(judge.judge_pair(item, cand, rival), "candidate", "rival")
        swapped = _winner_identity(judge.judge_pair(item, rival, cand), "rival", "candidate")
        is_tie = forward == "TIE" and swapped == "TIE"
        if is_tie:
            ties += 1
        elif forward != "TIE" or swapped != "TIE":
            decisive += 1
            if forward != swapped:
                flips += 1
        details.append(
            {
                "id": item["id"],
                "forward_winner": forward,
                "swapped_winner": swapped,
                "flipped": (not is_tie) and forward != swapped,
            }
        )
    return {
        "judge": judge.name,
        "supported": True,
        "n": len(details),
        "decisive": decisive,
        "ties": ties,
        "flips": flips,
        "flip_rate": (flips / decisive) if decisive else None,
        "details": details,
    }

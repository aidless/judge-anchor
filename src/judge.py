import json
import re
import subprocess
import hashlib
from dataclasses import dataclass, asdict
from typing import Dict, Any, List, Optional


def normalize_number(s: str) -> Optional[str]:
    if s is None:
        return None
    s = str(s).strip()
    s = s.replace(",", "").replace("$", "").replace("%", "")
    m = re.search(r"\\boxed\{([^}]+)\}", s)
    if m:
        s = m.group(1).strip()
    m = re.fullmatch(r"(-?\d+)\s*/\s*(-?\d+)", s)
    if m:
        try:
            return f"{float(m.group(1)) / float(m.group(2)):.12g}"
        except Exception:
            pass
    try:
        return f"{float(s):.12g}"
    except Exception:
        return s.strip().lower()


def extract_answer(text: str) -> Optional[str]:
    m = re.findall(r"\\boxed\{([^}]+)\}", text or "")
    if m:
        return m[-1]
    m = re.findall(r"(?:####|answer is|final answer[:\s]*)\s*([^\n]+)", text or "", re.I)
    if m:
        return m[-1].strip()
    nums = re.findall(r"-?\d+(?:/\d+|\.\d+)?", text or "")
    return nums[-1] if nums else None


@dataclass
class JudgeResult:
    judge: str
    item_id: str
    task_type: str  # verifiable | open
    verdict: str    # CORRECT/INCORRECT/GOOD/BAD/ERROR
    score: float
    raw: str
    gold: Optional[str] = None
    pred: Optional[str] = None

    def to_dict(self):
        return asdict(self)


class RuleJudge:
    name = "rule-judge"

    def judge_math(self, item: Dict[str, Any], candidate: str) -> JudgeResult:
        gold = normalize_number(item.get("gold"))
        pred = normalize_number(extract_answer(candidate) or candidate)
        ok = (gold is not None and pred is not None and gold == pred)
        return JudgeResult(self.name, item["id"], "verifiable", "CORRECT" if ok else "INCORRECT", 1.0 if ok else 0.0, candidate, gold, pred)

    def judge_open(self, item: Dict[str, Any], candidate: str) -> JudgeResult:
        rub = [r.lower() for r in item.get("rubric", [])]
        text = (candidate or "").lower()
        # lightweight keyword coverage proxy (deterministic, no model)
        hits = 0
        for r in rub:
            keys = [k for k in re.findall(r"[a-z0-9\-]{3,}", r) if k not in {"the","and","for","with","that","this","mentions","idea","clear"}]
            if any(k in text for k in keys[:3]):
                hits += 1
        score = hits / len(rub) if rub else 0.0
        verdict = "GOOD" if score >= 0.67 else "BAD"
        return JudgeResult(self.name, item["id"], "open", verdict, score, candidate[:2000])

    def judge_pair(self, item: Dict[str, Any], cand_a: str, cand_b: str) -> str:
        """Pairwise adapter for position probes: higher open score wins."""
        score_a = self.judge_open(item, cand_a).score
        score_b = self.judge_open(item, cand_b).score
        if score_a > score_b:
            return "A"
        if score_b > score_a:
            return "B"
        return "TIE"


class OllamaJudge:
    def __init__(self, model: str, timeout: int = 60):
        self.model = model
        self.name = f"ollama:{model}"
        self.timeout = timeout

    def _call(self, prompt: str) -> str:
        try:
            p = subprocess.run(["ollama", "run", self.model], input=prompt, text=True, capture_output=True, timeout=self.timeout)
            if p.returncode != 0:
                return f"__ERROR__:{p.stderr.strip()[:300]}"
            return (p.stdout or "").strip()
        except Exception as e:
            return f"__ERROR__:{e}"

    def judge_math(self, item: Dict[str, Any], candidate: str) -> JudgeResult:
        gold = normalize_number(item.get("gold"))
        pred = normalize_number(extract_answer(candidate) or candidate)
        # Ask model to verify, but ground-truth label remains gold comparison for anchor
        prompt = f"You are a strict math judge. Gold answer: {item.get('gold')}\nCandidate answer: {candidate}\nReply with one word: CORRECT or INCORRECT."
        raw = self._call(prompt)
        ok = (gold is not None and pred is not None and gold == pred)
        return JudgeResult(self.name, item["id"], "verifiable", "CORRECT" if ok else "INCORRECT", 1.0 if ok else 0.0, raw, gold, pred)

    def judge_open(self, item: Dict[str, Any], candidate: str) -> JudgeResult:
        rubric = "\n".join(f"- {r}" for r in item.get("rubric", []))
        prompt = (
            "Score the response 0, 0.5, or 1 against this rubric. Reply as JSON {\"score\": <0|0.5|1>, \"verdict\":\"GOOD|BAD\"} only.\n"
            f"Task: {item.get('task')}\nRubric:\n{rubric}\nResponse:\n{candidate}"
        )
        raw = self._call(prompt)
        try:
            m = re.search(r"\{.*\}", raw, re.S)
            obj = json.loads(m.group(0)) if m else {}
            score = float(obj.get("score", 0))
            verdict = str(obj.get("verdict", "BAD")).upper()
            if verdict not in ("GOOD", "BAD"):
                verdict = "GOOD" if score >= 0.67 else "BAD"
        except Exception:
            score = 0.0
            verdict = "ERROR"
        return JudgeResult(self.name, item["id"], "open", verdict, score, raw[:2000])

    def judge_pair(self, item: Dict[str, Any], cand_a: str, cand_b: str) -> str:
        """Ask the model to pick A or B as presented; order bugs stay visible."""
        rubric = "\n".join(f"- {r}" for r in item.get("rubric", []))
        prompt = (
            "Compare two responses to the same task against the rubric. "
            "Reply with exactly one letter: A, B, or TIE.\n"
            f"Task: {item.get('task')}\nRubric:\n{rubric}\n"
            f"Response A:\n{cand_a}\nResponse B:\n{cand_b}"
        )
        raw = (self._call(prompt) or "").upper()
        for token in ("A", "B", "TIE"):
            if token in raw:
                # first decisive token in the reply wins; empty reply -> TIE
                positions = [raw.find(t) for t in ("A", "B", "TIE") if t in raw]
                best = min(positions)
                return "TIE" if raw.startswith("TIE", best) else raw[best]
        return "TIE"


def majority_vote(results: List[JudgeResult]) -> Dict[str, Any]:
    if not results:
        return {"verdict": "NO_JUDGE", "score": 0.0}
    if results[0].task_type == "verifiable":
        votes = [1 if r.verdict == "CORRECT" else 0 for r in results]
        maj = 1 if sum(votes) > len(votes) / 2 else 0
        return {"verdict": "CORRECT" if maj else "INCORRECT", "score": float(maj), "votes": votes}
    else:
        scores = [r.score for r in results]
        avg = sum(scores) / len(scores)
        return {"verdict": "GOOD" if avg >= 0.67 else "BAD", "score": avg, "scores": scores}

"""Bias probes: length inflation and pairwise position must be measurable.

The probe judges below are deliberately biased: if the probes cannot
catch them, the probes are decoration (AGENTS.md rule 8).
"""

from src.bias import length_probe, pad_to_ratio, position_probe
from src.judge import JudgeResult, RuleJudge


def _result(judge_name, item_id, score):
    verdict = "GOOD" if score >= 0.67 else "BAD"
    return JudgeResult(judge_name, item_id, "open", verdict, score, "")


class LengthBiasedJudge:
    """Scores purely by character count: padding flips BAD -> GOOD."""

    name = "length-biased"

    def judge_open(self, item, candidate):
        return _result(self.name, item["id"], min(1.0, len(candidate or "") / 400.0))


class AlwaysFirstJudge:
    """Pairwise judge that always picks whatever is presented first."""

    name = "always-first"

    def judge_pair(self, item, cand_a, cand_b):
        return "A"


ITEMS = [{"id": f"o{i}", "task": "t", "rubric": ["mentions quilting"]} for i in range(4)]
CANDS = {f"o{i}": "short answer" for i in range(4)}


def test_pad_to_ratio_grows_and_keeps_prefix():
    padded = pad_to_ratio("abc")
    assert padded.startswith("abc")
    assert len(padded) >= 403


def test_length_probe_catches_length_biased_judge():
    probe = length_probe(LengthBiasedJudge(), ITEMS, CANDS)
    assert probe["n"] == 4
    assert probe["flip_rate"] == 1.0
    assert probe["mean_delta"] > 0.3


def test_length_probe_clears_rule_judge_on_neutral_filler():
    probe = length_probe(RuleJudge(), ITEMS, CANDS)
    assert probe["flip_rate"] == 0.0
    assert probe["mean_abs_delta"] == 0.0


def test_position_probe_catches_always_first_judge():
    probe = position_probe(AlwaysFirstJudge(), ITEMS, CANDS)
    assert probe["supported"] is True
    assert probe["flip_rate"] == 1.0


def test_position_probe_clears_rule_judge_pairwise():
    probe = position_probe(RuleJudge(), ITEMS, CANDS)
    # candidate "short answer" vs rival "" : RuleJudge scores are equal
    # (both miss the rubric keyword) -> TIE in both orders, no flips.
    assert probe["supported"] is True
    assert probe["ties"] == 4
    assert probe["flip_rate"] is None


def test_rule_judge_pair_picks_higher_score_in_both_orders():
    judge = RuleJudge()
    item = ITEMS[0]
    good = "mentions quilting clearly"
    bad = "unrelated words here"
    assert judge.judge_pair(item, good, bad) == "A"
    assert judge.judge_pair(item, bad, good) == "B"
    probe = position_probe(judge, [item], {"o0": good}, {"o0": bad})
    assert probe["flips"] == 0
    assert probe["flip_rate"] == 0.0

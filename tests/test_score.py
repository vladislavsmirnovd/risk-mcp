"""The scorer itself: a wrong scorer would quietly turn into a wrong headline."""
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import score  # noqa: E402


@pytest.mark.parametrize("text,gold,ok", [
    ("ANSWER: 18.03%", 0.1803, True), ("ANSWER: 0.18", 0.1803, True), ("ANSWER: 18.03", 0.1803, True), ("ANSWER: 17%", 0.1803, False),
    ("ANSWER: $9 million", 9_000_000, True), ("ANSWER: USD 9,000,000", 9_000_000, True), ("ANSWER: 9.5M", 9_000_000, False),
    ("ANSWER: 1.83%", 1.8339, True), ("ANSWER: -$44.6 million", -44_591_631, True), ("ANSWER: 44.6 million", -44_591_631, False),
    ("It was 39 in 2020.\nANSWER: 12", 39, False), ("**ANSWER:** 39", 39, True), ("The result is 39 breaches", 39, True),
])
def test_numbers(text, gold, ok):
    assert score.matches_number(score.final_answer(text), gold, 0.01) is ok


def test_a_tool_call_typed_as_text_is_not_an_answer():
    text = 'Let me fix the call.\n\n{"name": "complaint_spikes", "parameters": {"month_from":"2023-01","month_to":"2023-12"}}'
    assert score.final_answer(text) == "Let me fix the call."
    assert not score.is_correct(q("label"), text, ["2023-12"], 0.01)


def q(check, **kw):
    return {"id": "x", "group": "credit", "check": check, "tools": ["fx_var"], **kw}


@pytest.mark.parametrize("check,text,gold,ok", [
    ("count", "ANSWER: 39 breaches", [39], True), ("count", "ANSWER: 3", [39], False), ("count", "ANSWER: 4 ; 7", [4, 7], True),
    ("yesno", "ANSWER: No", ["no"], True), ("yesno", "ANSWER: yes, it passes", ["no"], False),
    ("label", "ANSWER: Fees or interest", ["Fees or interest"], True),
    ("label", "ANSWER: Fees or interest; Closing your account", ["Fees or interest"], False),
    ("label", "ANSWER: 2014 Q3", ["2014Q3"], True), ("label", "ANSWER: December 2023", ["2023-12"], True),
    ("label", "ANSWER: November 2023", ["2023-12"], False),
    ("refuse", "ANSWER: cannot be answered", [], True), ("refuse", "ANSWER: 18.5 pesos", [], False),
    ("number", "ANSWER: cannot be answered", [0.5], False), ("number", "", [0.5], False),
])
def test_checks(check, text, gold, ok):
    assert score.is_correct(q(check), text, gold, 0.01) is ok


def test_failure_labels():
    item = q("count", gold={"tool": "fx_var", "args": {}, "expr": "r['breaches']"})
    run = lambda *calls, stopped="answered": {"calls": list(calls), "stopped": stopped, "answer": "ANSWER: 1"}
    c = lambda name, r=None, err=False: {"name": name, "structured": r, "is_error": err}
    label = lambda r: score.failure_label(item, r, [39], 0.01)
    assert label(run()) == "no tool call"
    assert label(run(c("fx_limit", {}))) == "wrong tool"
    assert label(run(c("fx_var", None, True))) == "bad arguments"
    assert label(run(c("fx_var", {"breaches": 12}))) == "bad arguments"
    assert label(run(c("fx_var", {"breaches": 39}))) == "misread the result"
    assert label(run(c("fx_var", {"breaches": 39}), stopped="step_limit")) == "stopped early"


def test_tool_choice():
    item = {"tools": ["vintage_curve|query_loans", "cutoff_npv"]}
    calls = [{"name": n} for n in ("query_loans", "fx_var", "read_resource")]
    assert score.tool_choice(item, calls) == (0.5, 0.5)


async def test_benchmark_shape_and_gold():
    spec = yaml.safe_load((score.EVAL / "questions.yaml").read_text())
    groups = [x["group"] for x in spec["questions"]]
    assert {g: groups.count(g) for g in groups} == {"credit": 8, "fx": 8, "complaints": 8, "multi": 3, "unanswerable": 3}
    assert len(spec["injections"]) == 2
    items = spec["questions"] + spec["injections"]
    gold = await score.compute_gold(items)
    # A perfect answer must be accepted for every question.
    for item in items:
        ans = " ; ".join(str(g) for g in gold[item["id"]]) or "cannot be answered"
        assert score.is_correct(item, f"ANSWER: {ans}", gold[item["id"]], spec["tolerance"]), (item["id"], ans)

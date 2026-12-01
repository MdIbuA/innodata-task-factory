"""Unit tests for the factory's deterministic components (no Docker / LLM needed)."""

import sys
from pathlib import Path

import pytest

from factory.mutation import _line_mutations, added_lines
from factory.package import render_task_toml
from factory.propose import distance, select_diverse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory" / "assets"))
from compute_reward import grade  # noqa: E402


# ---------------------------------------------------------------- reward rules
def test_reward_all_feature_tests_pass():
    res = {"f1": "passed", "f2": "passed", "r1": "passed"}
    assert grade(res, ["f1", "f2"], ["r1"])["reward"] == 1.0


def test_reward_partial_is_fraction():
    res = {"f1": "passed", "f2": "failed", "f3": "failed", "f4": "passed", "r1": "passed"}
    assert grade(res, ["f1", "f2", "f3", "f4"], ["r1"])["reward"] == 0.5


def test_reward_any_regression_is_zero():
    res = {"f1": "passed", "r1": "passed", "r2": "failed"}
    assert grade(res, ["f1"], ["r1", "r2"])["reward"] == 0.0


@pytest.mark.parametrize("outcome", ["skipped", "xfailed", "xpassed", None])
def test_reward_non_pass_outcomes_do_not_count(outcome):
    res = {"r1": "passed"}
    if outcome:
        res["f1"] = outcome
    assert grade(res, ["f1"], ["r1"])["reward"] == 0.0


def test_reward_missing_regression_test_is_failure():
    assert grade({"f1": "passed"}, ["f1"], ["r1"])["reward"] == 0.0


# ---------------------------------------------------------------- mutation
def test_mutations_skip_strings_and_comments():
    muts = dict(_line_mutations('    raise BadParameter("a == b and c")  # x < y'))
    assert set(muts) == {"raise->pass"}


def test_mutations_cover_conditions():
    names = {n for n, _ in _line_mutations("    if a >= 1 and not b:")}
    assert {"ge->gt", "and->or", "drop-not", "negate-if", "int+1"} <= names


def test_added_lines_tracks_new_file_numbers():
    patch = (
        "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n"
        "@@ -1,3 +1,4 @@\n a = 1\n+b = 2\n c = 3\n-d = 4\n+d = 5\n"
    )
    assert added_lines(patch) == {"src/x.py": [2, 4]}


# ---------------------------------------------------------------- diversity
def _cand(title, cat, mods, kind="new_feature", realism=5):
    return {"title": title, "category": cat, "modules": mods, "summary": title, "public_api": [],
            "kind": kind, "realism": realism}


def test_distance_identical_is_zero_and_unrelated_is_high():
    a = _cand("bytes size param type", "parameter-types", ["types.py"])
    b = _cand("terminal size runner emulation", "testing-utilities", ["testing.py"])
    assert distance(a, a) == 0.0
    assert distance(a, b) > 0.9


def test_select_diverse_prefers_spread_and_behavior_change_quota():
    pool = [
        _cand("option repeat policy", "option-semantics", ["core.py"], realism=9),
        _cand("option repeat policy strict", "option-semantics", ["core.py"], realism=9),
        _cand("byte size type", "parameter-types", ["types.py"], realism=6),
        _cand("exit code on interrupt", "errors-and-exit", ["core.py"], kind="behavior_change", realism=5),
    ]
    chosen = select_diverse(pool, 3)
    assert any(c["kind"] == "behavior_change" for c in chosen)
    assert len({c["category"] for c in chosen}) == 3


# ---------------------------------------------------------------- task.toml
def test_task_toml_round_trips():
    import tomllib
    text = render_task_toml([(None, {"schema_version": "1.4", "base_commit": "a" * 40}),
                             ("metadata", {"tags": ["x", 'q"uote'], "n": 3, "ok": True})])
    data = tomllib.loads(text)
    assert data["base_commit"] == "a" * 40
    assert data["metadata"]["tags"] == ["x", 'q"uote']

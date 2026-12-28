"""Regression criteria for the fixed history cohort."""

import pytest

from check_lineage import regression_reason


@pytest.mark.parametrize(("old", "current", "reason"), [
    (("hit", "partial"), ("miss", "partial"), "lost predecessor"),
    (("miss", "partial"), ("wrong", "partial"), "wrong"),
    (("control", "complete"), ("wrong", "partial"), "wrong"),
    (("control", "complete"), ("miss", "partial"), "lost control"),
    (("miss", "partial"), ("miss", "complete"), "new complete miss"),
    (("miss", "complete"), ("miss", "complete"), None),
    (("miss", "partial"), ("hit", "partial"), None),
    (("hit", "partial"), ("unavailable", "unavailable"), "unavailable"),
])
def test_fixed_regression(old, current, reason):
    def row(values):
        return dict(outcome=values[0], status=values[1])
    assert regression_reason(row(old), row(current)) == reason


def test_link_without_prior_history():
    old = dict(outcome="hit", status="partial", earlier=True)
    assert regression_reason(old, dict(old, earlier=False)) == "lost earlier commit"


def test_inferred_conversion_must_keep_the_parent_and_warning():
    old = dict(outcome="hit", status="partial", link="inferred_receiver_change",
               previous_commit="parent", previous_line=70)
    assert regression_reason(old, dict(old, status="complete")) == "unmarked inference"
    assert regression_reason(old, dict(old, previous_line=71)) == "changed parent evidence"
    assert regression_reason(old, dict(old, previous_commit="other")) == "changed parent evidence"
    assert regression_reason(old, dict(old)) is None

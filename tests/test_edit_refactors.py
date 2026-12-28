"""Only downgrade weak overlaps for structurally narrow refactors."""

import pytest

from repolens_brain.core.edit_risk import EditComparison
from repolens_brain.core.history_evidence import python_definitions


def definition(body):
    source = "def convert(value):\n" + "\n".join("    " + s for s in body.splitlines())
    return python_definitions(source)["convert", None]


def compare(before, current, proposed):
    original = definition(current)
    edit = EditComparison(original, definition(proposed))
    return edit.compare(definition(before), original)


def test_single_use_local_can_downgrade_overlap():
    assert compare("return render(value)",
                   "return render(value, max(0, value))",
                   "count = max(0, value)\nreturn render(value, count)") is None


@pytest.mark.parametrize("current,proposed", [
    ("return ok and check(value)", "tmp = check(value)\nreturn ok and tmp"),
    ("return load() + check(value)", "tmp = check(value)\nreturn load() + tmp"),
    ("return render(load(), check(value))", "tmp = check(value)\nreturn render(load(), tmp)"),
    ("return [check(value) for _ in data]", "tmp = check(value)\nreturn [tmp for _ in data]"),
    ("return check(value) if ok else None", "tmp = check(value)\nreturn tmp if ok else None"),
    ("return render(max(0, value))", "tmp = max(1, value)\nreturn render(tmp)"),
    ("return value + check(value)", "value = check(value)\nreturn value + value"),
])
def test_extraction_must_preserve_the_expression_and_eager_position(current, proposed):
    assert compare("return value", current, proposed)["kind"] == "overlap"


def test_exact_historical_reversal_beats_extraction_heuristic():
    proposed = "count = max(0, value)\nreturn render(count)"
    assert compare(proposed, "return render(max(0, value))", proposed)["kind"] == "rollback"


HANDLER = """while True:
    try:
        consume(value)
    except StopIteration:
        break"""


def test_terminal_handler_return_matches_loop_exit():
    assert compare("consume(value)", HANDLER, HANDLER.replace("break", "return")) is None


@pytest.mark.parametrize("tail,replacement", [
    ("\ncleanup()", "return"), ("\nreturn 1", "return"),
    ("", "return 1"), ("\nelse:\n    cleanup()", "return"),
])
def test_other_exits_keep_overlaps(tail, replacement):
    current = HANDLER + tail
    assert compare("consume(value)", current, current.replace("break", replacement))["kind"] == "overlap"

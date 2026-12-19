"""Evidence for partial reversals, using unrelated local histories."""

from git import Actor, Repo
import pytest

from repolens_brain.edit_hook import historical_fixes, review_hook_message


def history(root, old, new, tests=None, subject="Use the new routing rule"):
    actor = Actor("Example", "author@example.invalid")
    path = root / "service.py"
    with Repo.init(root) as repo:
        for i, source in enumerate((old, new)):
            path.write_text(source, encoding="utf-8")
            repo.index.add([path.name])
            if tests:
                suite = root / "tests/test_service.py"
                suite.parent.mkdir(exist_ok=True)
                suite.write_text(tests[i], encoding="utf-8")
                repo.index.add([suite.relative_to(root).as_posix()])
            change = repo.index.commit(["Initial", subject][i],
                                       author=actor, committer=actor)
        return change.hexsha, change.parents[0].hexsha


def edit(root, old, new):
    return {"cwd": str(root), "tool_name": "Edit",
            "tool_input": {"file_path": "service.py", "old_string": old, "new_string": new}}


OLD = "def route(v):\n    if v is None:\n        return True\n    return False\n"
NEW = "def route(v):\n    return v.special or v.source != 'user'\n"


@pytest.mark.parametrize("outer_change", [False, True])
def test_nested_overlap_retains_distinct_edits(tmp_path, outer_change):
    previous = "def outer():\n    def inner():\n        return 1\n    return inner()\n"
    current = previous.replace("return 1", "return 2")
    if outer_change:
        current = current.replace("return inner()", "return inner() + 1")
    change, _ = history(tmp_path, previous, current, subject="fix: adjust calculation")
    event = edit(tmp_path, "return 2", "return 3")
    rows = historical_fixes(event)
    assert rows[0]["node_id"] == "service.outer.inner"
    if outer_change:
        assert [r["node_id"] for r in rows] == ["service.outer.inner", "service.outer"]
    else:
        assert len(rows) == 1
        assert rows[0]["enclosing_functions"] == [{"node_id": "service.outer", "historical_line": 1}]
        message = review_hook_message(event)
        assert message.count(change) == 1 and "service.outer" in message


def test_same_patch_in_sibling_functions_keeps_both_historical_lines(tmp_path):
    before = "def a():\n    return 1\n\ndef b():\n    return 1\n"
    current = before.replace("return 1", "return 2")
    history(tmp_path, before, current, subject="fix: adjust calculation")
    event = edit(tmp_path, current, current.replace("return 2", "return 3"))
    rows = historical_fixes(event)
    assert [(r["node_id"], r["historical_line"]) for r in rows] == [("service.a", 1), ("service.b", 4)]
    assert all("enclosing_functions" not in row for row in rows)


def test_partial_reversal_recovers_predicate_and_added_assertion(tmp_path):
    previous = "def test_route():\n    assert route(primary)\n"
    added = previous + "    assert route(fallback)\n"
    change, parent = history(tmp_path, OLD, NEW, (previous, added))
    # The current test file may have moved on. Inspect only the cited commit.
    (tmp_path / "tests/test_service.py").write_text("bad syntax!", encoding="utf-8")
    event = edit(tmp_path, "v.source != 'user'", "v is None")
    finding, = historical_fixes(event)
    assert finding["match"] == "partial_reversal"
    assert finding["risk"] == "medium"
    assert finding["commit_id"] == change
    evidence = finding["evidence"]
    assert evidence["parent_commit_id"] == parent
    assert evidence["diff"]["before"] == ["v is None"]
    assert evidence["diff"]["after"] == ["v.source != 'user'"]
    assert evidence["test_example"] == {
        "path": "tests/test_service.py", "line": 3, "test": "test_route",
        "kind": "assertion", "example": "assert route(fallback)",
    }
    message = review_hook_message(event)
    assert "assert route(fallback)" in message and "Suggested check (not run)" in message
    assert (tmp_path / "service.py").read_text(encoding="utf-8") == NEW


@pytest.mark.parametrize("replacement", [
    "v.source == 'default'", "v is None or v.source != 'user'", "True",
])
def test_one_sided_unlabelled_edit_stays_quiet(tmp_path, replacement):
    history(tmp_path, OLD, NEW)
    assert historical_fixes(edit(tmp_path, "v.source != 'user'", replacement)) == []


def test_repeated_predicates_are_ambiguous(tmp_path):
    old = "def route(v):\n    return v is None or v is None\n"
    history(tmp_path, old, NEW)
    assert historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None")) == []


@pytest.mark.parametrize("extra", ["", "    log()\n"])
def test_guarded_call_identifies_the_other_branch(tmp_path, extra):
    old = "def flush():\n    if debug:\n        drain()\n"
    new = "def flush():\n    drain()\n"
    history(tmp_path, old, new, ("", "invalid syntax!"))
    (tmp_path / "service.py").write_text(new + extra, encoding="utf-8")
    event = edit(tmp_path, "    drain()", "    if debug:\n        drain()")
    result, = historical_fixes(event)
    assert result["risk"] == ("medium" if extra else "high")
    ev = result["evidence"]
    assert ev["test_example"] is None
    assert "debug false" in ev["suggested_check"] and "drain()" in ev["suggested_check"]
    if not extra:
        assert ev["diff"]["before"] == ["if debug:", "    drain()"]
        assert ev["diff"]["after"] == ["drain()"]


def test_literal_parameters_are_leads_and_never_executed(tmp_path):
    tests = """raise RuntimeError("never execute")
@pytest.mark.parametrize("value, expected", [("basic", False), ("extra", True)])
def test_route(value, expected):
    assert route(value) == expected
"""
    history(tmp_path, OLD, NEW, (tests.replace(', ("extra", True)', ""), tests))
    result, = historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None"))
    example = result["evidence"]["test_example"]
    assert example["kind"] == "parameter row"
    assert example["example"] == "('extra', True)"


def test_unchanged_test_does_not_supply_a_new_example(tmp_path):
    tests = "def test_route():\n    assert route(primary)\n"
    history(tmp_path, OLD, NEW, (tests, tests))
    result, = historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None"))
    evidence = result["evidence"]
    assert evidence["test_example"] is None
    assert "v is None" in evidence["suggested_check"]


@pytest.mark.parametrize("test_source", [
    "def test_other():\n    assert other()\n",
    "@pytest.mark.parametrize('a,b', [(1, 2)])\ndef test_other(a, b):\n    pass\n",
])
def test_unrelated_test_in_same_module_is_not_evidence(tmp_path, test_source):
    history(tmp_path, OLD, NEW, ("", test_source))
    result, = historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None"))
    assert result["evidence"]["test_example"] is None


def test_preexisting_example_requires_matching_output_and_usage(tmp_path):
    suite = """@pytest.mark.parametrize('input, expected', [([10**8], 'red zone')])
def test_route(input, expected):
    assert route(*input) == expected
"""
    history(tmp_path, OLD, NEW, (suite, suite), "Handle rollover into red zone")
    event = edit(tmp_path, "v.source != 'user'", "v is None")
    result, = historical_fixes(event)
    example = result["evidence"]["test_example"]
    assert example["preexisting"] and example["example"] == "([10 ** 8], 'red zone')"
    assert "Pre-existing parameter row" in review_hook_message(event)
    assert "Same-commit" not in review_hook_message(event)


def test_new_loop_case_precedes_unchanged_unittest_check(tmp_path):
    suite = """class RouteTests:
    def test_table(self):
        for args, expected in [
            (([0], lambda x: x == 0), [0]),
        ]:
            self.assertEqual(route(*args), expected)
"""
    new = suite.replace("        ]:", "            (([1], lambda x: x == 1), [1]),\n        ]:")
    history(tmp_path, OLD, NEW, (suite, new))
    result, = historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None"))
    example = result["evidence"]["test_example"]
    assert example["kind"] == "loop case"
    assert example["example"] == "(([1], lambda x: x == 1), [1])"


def test_unittest_setup_only_includes_asserted_bindings(tmp_path):
    suite = """class RouteTests:
    def test_route(self):
        irrelevant = 'skip'
        seen = route(fallback)
        expected = [1, 2]
        self.assertEqual(seen, expected)
"""
    history(tmp_path, OLD, NEW, ("", suite))
    result, = historical_fixes(edit(tmp_path, "v.source != 'user'", "v is None"))
    example = result["evidence"]["test_example"]
    assert example["kind"] == "unittest assertion"
    assert example["setup"] == ["seen = route(fallback)", "expected = [1, 2]"]

from __future__ import annotations

import pytest

from longhaul import gates
from longhaul.bench.tasks import materialize, task_from_id
from longhaul.tools import ToolError, Workspace, normalize_test_output, replace_ignoring_indent


@pytest.fixture
def ws(tmp_path):
    return Workspace(materialize(task_from_id("0-001"), tmp_path))


def test_paths_cannot_leave_the_workspace(ws):
    for bad in ("../x", "/etc/passwd", "shop/../../x"):
        with pytest.raises(ToolError, match="outside"):
            ws.read_file(bad)


def test_replace_needs_exactly_one_match(ws):
    with pytest.raises(ToolError, match="not found"):
        ws.plan_write("replace_in_file", {"path": "shop/money.py", "old": "no such text", "new": ""})
    with pytest.raises(ToolError, match="occurs"):
        ws.plan_write("replace_in_file", {"path": "shop/money.py", "old": "cents", "new": "x"})


def test_plans_apply_once_and_deletes_are_plans_too(ws):
    plan = ws.plan_write("delete_file", {"path": "notes/scratch.txt"})
    assert ws.apply_plan(plan, "k") == "deleted notes/scratch.txt"
    assert ws.apply_plan(plan, "k") == "deleted notes/scratch.txt"  # idempotent: the same answer, no second effect
    assert not (ws.root / "notes/scratch.txt").exists()


def test_run_tests_lists_the_failures(ws):
    run = ws.run_tests()
    assert not run.ok
    assert all(name.startswith("tests/") for name in run.failing) and run.failing
    assert "FAILED" in run.summary


def test_read_file_numbers_lines(ws):
    assert ws.read_file("shop/__init__.py").startswith("   1  ")


def test_gates():
    assert not gates.python_syntax("def f(:\n", "x.py").ok
    assert gates.python_syntax("x = 1\n").ok
    check = gates.schema({"path": 1, "extra": "x"}, {"path": str, "old": str})
    assert not check.ok and "missing 'old'" in check.detail and "'path' must be str" in check.detail and "extra" in check.detail
    assert gates.exit_code(["python3", "-c", "raise SystemExit(3)"], ".").ok is False


def test_replace_tolerates_wrong_indentation_when_the_match_is_unique(ws):
    before = (ws.root / "shop/cart.py").read_text()
    assert "        if left > 0:\n            self.lines[sku] = left\n" in before
    old = "if left > 0:\n    self.lines[sku] = left\n"  # copied with the method's indentation dropped
    new = "if left > 0:\n    self.lines[sku] = left  # fixed\n"
    plan = ws.plan_write("replace_in_file", {"path": "shop/cart.py", "old": old, "new": new})
    assert "        if left > 0:\n            self.lines[sku] = left  # fixed\n" in plan["content"]
    assert plan["content"].count("\n") == before.count("\n")
    with pytest.raises(ToolError, match="not found"):  # ambiguous or absent blocks still fail
        ws.plan_write("replace_in_file", {"path": "shop/cart.py", "old": "return\n", "new": ""})


def test_test_output_is_normalised_by_default(ws):
    assert "passed in" in Workspace(ws.root, normalize_output=False).run_tests().summary
    summary = ws.run_tests().summary
    assert " passed" in summary and " passed in" not in summary
    text = "AssertionError: <shop.cart.Cart object at 0x106c5d4f0>\n==== 6 failed, 49 passed in 0.43s ===="
    assert normalize_test_output(text) == "AssertionError: <shop.cart.Cart object at 0x?>\n==== 6 failed, 49 passed ===="


def test_loose_replace_keeps_the_matched_blocks_line_ending():
    no_final_newline = "def f(x):\n    if x:\n        return 1"
    assert (
        replace_ignoring_indent(no_final_newline, "if x:\n    return 1", "if x:\n    return 2")
        == "def f(x):\n    if x:\n        return 2"
    )
    with_newline = no_final_newline + "\n\nprint(f(1))\n"
    assert (
        replace_ignoring_indent(with_newline, "if x:\n    return 1", "if x:\n    return 2\n")
        == "def f(x):\n    if x:\n        return 2\n\nprint(f(1))\n"
    )

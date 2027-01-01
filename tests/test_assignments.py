"""Assignment-related feature tests: walrus operator, chained assignment,
positional star-unpacking, and AnnAssign annotation uses.

Uses tests/test_code/features.py.
"""

import logging
import os

import pytest

from pyan.analyzer import CallGraphVisitor
from tests.test_analyzer import get_in_dict, get_node

TESTS_DIR = os.path.dirname(__file__)
PREFIX = "test_code.features"


@pytest.fixture
def v():
    filenames = [os.path.join(TESTS_DIR, "test_code/features.py")]
    return CallGraphVisitor(filenames, root=TESTS_DIR, logger=logging.getLogger())


# --- Walrus operator ---

def test_walrus_uses_len(v):
    """Walrus `if (n := len(data))` creates uses edge to len."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.walrus_caller")
    get_node(uses, "*.len")


def test_walrus_uses_target(v):
    """After walrus binding, walrus_target(n) is called."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.walrus_caller")
    get_node(uses, f"{PREFIX}.walrus_target")


def test_walrus_attr_resolution(v):
    """Walrus-bound name resolves attribute access: (r := Result()).process()."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.walrus_method")
    get_node(uses, f"{PREFIX}.Result")
    get_node(uses, f"{PREFIX}.Result.process")


# --- Chained assignment ---

def test_chained_assign(v):
    """Chained assignment `a = b = Alpha()` should resolve through."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.chained_assign")
    get_node(uses, f"{PREFIX}.Alpha.alpha_method")


# --- Starred unpacking (positional matching) ---

def test_star_at_end(v):
    """a, b, *c = Alpha(), Beta(), Gamma(), Delta() — positional binding."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.star_at_end")
    # a binds to Alpha, b binds to Beta — positional, not Cartesian
    get_node(uses, f"{PREFIX}.Alpha.alpha_method")
    get_node(uses, f"{PREFIX}.Beta.beta_method")
    # alpha_method should NOT resolve on Beta (would happen with Cartesian)
    names = [n.get_name() for n in uses]
    assert f"{PREFIX}.Beta.alpha_method" not in names


def test_star_in_middle(v):
    """a, *b, c = Alpha(), Beta(), Gamma(), Delta() — positional binding."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.star_in_middle")
    # a binds to Alpha, c binds to Delta — positional
    get_node(uses, f"{PREFIX}.Alpha.alpha_method")
    get_node(uses, f"{PREFIX}.Delta.delta_method")
    names = [n.get_name() for n in uses]
    assert f"{PREFIX}.Delta.alpha_method" not in names


def test_star_at_start(v):
    """*a, b = Alpha(), Beta(), Gamma() — positional binding."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.star_at_start")
    # b binds to Gamma (last element) — positional
    get_node(uses, f"{PREFIX}.Gamma.gamma_method")
    names = [n.get_name() for n in uses]
    assert f"{PREFIX}.Alpha.gamma_method" not in names


# --- AnnAssign annotation uses ---

def test_annassign_annotation_uses(v):
    """result: MyType = None creates uses edge to MyType (from annotation)."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.annotated_func")
    get_node(uses, f"{PREFIX}.MyType")


# --- Expressions inside assignment targets ---

@pytest.mark.parametrize("callee", ["slot_index", "slot_owner", "deep_index"])
def test_calls_inside_a_target_are_uses(v, callee):
    """Python evaluates a target's index and base before storing: `table[slot_index()] = 1` calls it."""
    uses = get_in_dict(v.uses_edges, f"{PREFIX}.store_through_targets")
    get_node(uses, f"{PREFIX}.{callee}")


# --- Attributes on named functions ---


def test_function_locals_are_not_attributes():
    v = CallGraphVisitor.from_sources([("""
class Local:
    @staticmethod
    def run(): pass

def helper():
    stash = Local
    def hidden(): pass
    hidden()
    stash.run()

def caller():
    helper.stash()
    helper.stash.run()
    helper.hidden()
""", "mod")])
    inside = {n.get_name() for n in get_in_dict(v.uses_edges, "mod.helper")}
    outside = {n.get_name() for n in get_in_dict(v.uses_edges, "mod.caller")}
    assert {"mod.Local.run", "mod.helper.hidden"} <= inside
    assert outside.isdisjoint({"mod.Local", "mod.Local.run", "mod.helper.hidden"})
    assert "mod.helper" in outside


def test_function_attribute_and_local_can_share_a_name():
    # The reader is analyzed before the assignment. By the second pass the
    # attribute must survive revisiting the function body and its local binding.
    v = CallGraphVisitor.from_sources([("""
class Local:
    @staticmethod
    def run(): pass

class Exported:
    @staticmethod
    def run(): pass

def helper():
    stash = Local
    stash.run()

def caller():
    helper.stash()
    helper.stash.run()

helper.stash = Exported
""", "mod")])
    inside = {n.get_name() for n in get_in_dict(v.uses_edges, "mod.helper")}
    outside = {n.get_name() for n in get_in_dict(v.uses_edges, "mod.caller")}
    assert "mod.Local.run" in inside
    assert {"mod.Exported", "mod.Exported.run"} <= outside
    assert outside.isdisjoint({"mod.Local", "mod.Local.run"})

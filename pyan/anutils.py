#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Utilities for analyzer."""

import ast
from fnmatch import fnmatch
from glob import glob
import logging
import os
import os.path

from .node import Flavor

logger = logging.getLogger(__name__)

# Files that, when present in a directory, mark it as a project root rather
# than a PEP 420 namespace package.  Used by :func:`infer_root` to decide
# whether to emit an ambiguity advisory.
_PROJECT_ROOT_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg")

# Built-in registry of namespace-constructor fully-qualified names.  When a
# binding's RHS is ``Call(func=...)`` whose resolved import-origin matches one
# of these, the LHS Node is upgraded to :data:`Flavor.NAMESPACE_OBJECT` and
# its scope is populated with the call's keyword arguments.  See ``#129``.
#
# The registry is user-extensible via the CLI flag
# ``--namespace-constructor FQN`` (and via the ``namespace_constructors``
# kwarg on ``CallGraphVisitor`` / ``create_callgraph``).  If a constructor is
# common enough to be worth bundling, please file an issue at
# https://github.com/Technologicat/pyan/issues so it can be added here.
#
# ``unpythonic.env.env`` (canonical) and ``unpythonic.env`` (top-level
# re-export — same name as the submodule, due to historical naming) are
# both listed: pyan can only collapse them onto a single Node if
# ``unpythonic``'s source tree is part of the analyzed set, which it isn't
# for any application *using* unpythonic.
NAMESPACE_CONSTRUCTORS = frozenset({
    "unpythonic.env.env",
    "unpythonic.env",
    "types.SimpleNamespace",
    "argparse.Namespace",
})

# Name prefixes used for the synthetic Nodes that represent anonymous
# scopes (lambdas and comprehensions). The analyzer tags each one with a
# ``.<kind>.<index>`` suffix; the prefix alone identifies the kind.
# Used by analyze_scopes to decide what counts as an anonymous child
# scope, and by the postprocess collapse_inner pass to fold those Nodes
# back into their parent.
ANON_SCOPE_NAMES = frozenset({"lambda", "listcomp", "setcomp", "dictcomp", "genexpr"})


def normalize_symtable_scope_name(name):
    """Return the bare scope name `symtable` reports, without any angle brackets.

    Python 3.15 renamed the anonymous scopes `symtable` reports, to agree with the
    corresponding code objects' `co_name`: `lambda` became `<lambda>` and `genexpr`
    became `<genexpr>`. Stripping the brackets keeps one vocabulary — the one in
    `ANON_SCOPE_NAMES` — across every supported Python.

    That matters beyond the lookup: these names reach the generated graphs as part
    of node names such as `mymodule.make_adder.lambda.0`, so adopting whichever
    spelling the running interpreter happens to use would make a project's call
    graph depend on the Python it was generated with.

    Source-level names cannot contain angle brackets, so there is nothing else this
    can collide with.
    """
    if len(name) > 2 and name.startswith("<") and name.endswith(">"):
        return name[1:-1]
    return name


def split_qualified_name(qualified_name):
    """Split a fully qualified dotted name into ``(namespace, name)``.

    Not ``rsplit(".", 1)``. An anonymous scope is named in two dotted pieces —
    ``lambda.0``, ``listcomp.1`` — so the naive split takes the index for the
    name and leaves a namespace one component short. Nothing complains: the
    result is still a valid dotted string, and `get_node` will create a Node
    under it, which then holds edges no other lookup can find.

    A top-level name splits to ``("", name)``.
    """
    parts = qualified_name.split(".")
    if len(parts) >= 2 and parts[-1].isdigit() and parts[-2] in ANON_SCOPE_NAMES:
        return ".".join(parts[:-2]), f"{parts[-2]}.{parts[-1]}"
    return ".".join(parts[:-1]), parts[-1]


def parent_namespace(qualified_name):
    """Return the namespace containing *qualified_name*, or ``""`` at the top level."""
    return split_qualified_name(qualified_name)[0]


def enclosing_namespaces(qualified_name):
    """Yield *qualified_name*, then each namespace enclosing it, outward.

    ``"pkg.mod.f.lambda.0"`` yields that, then ``"pkg.mod.f"``, ``"pkg.mod"``,
    ``"pkg"``. Ends before the empty namespace, so a top-level name yields only
    itself.
    """
    ns = qualified_name
    while ns:
        yield ns
        ns = parent_namespace(ns)


__all__ = [
    "ANON_SCOPE_NAMES",
    "ExecuteInInnerScope",
    "NAMESPACE_CONSTRUCTORS",
    "Scope",
    "UnresolvedSuperCallError",
    "canonize_exprs",
    "enclosing_namespaces",
    "expand_sources",
    "format_alias",
    "get_ast_node_name",
    "get_module_name",
    "infer_root",
    "normalize_symtable_scope_name",
    "parent_namespace",
    "resolve_import",
    "resolve_method_resolution_order",
    "split_qualified_name",
    "warn_on_namespace_root_import",
]


def expand_sources(patterns, exclude=None):
    """Expand source file patterns, treating directories as ``dir/**/*.py``.

    Accepts a list of file paths, glob patterns, or directory paths.
    Directories are expanded to ``dir/**/*.py`` recursively.

    Args:
        patterns: list of file paths, glob patterns, or directory paths.
        exclude: optional list of fnmatch patterns to exclude from the
            result.  Patterns without a path separator are matched
            against the basename (e.g. ``"test_*.py"``); patterns with
            a separator are matched against the full path (e.g.
            ``"*/tests/*"``).
    """
    result = []
    for pat in patterns:
        if os.path.isdir(pat):
            pat = os.path.join(pat, "**", "*.py")
        result.extend(glob(pat, recursive=True))
    if exclude:
        result = [f for f in result if not _matches_exclude(f, exclude)]
    return result


def _matches_exclude(filepath, patterns):
    """Return True if *filepath* matches any of the exclusion *patterns*."""
    for pat in patterns:
        if os.sep in pat or "/" in pat:
            if fnmatch(filepath, pat):
                return True
        else:
            if fnmatch(os.path.basename(filepath), pat):
                return True
    return False


def infer_root(filenames):
    """Infer the project root from a list of ``.py`` file paths.

    Finds the deepest common ancestor directory of all *filenames*,
    then walks up while the directory contains ``__init__.py`` (those
    are packages, not the root).  The first directory without
    ``__init__.py`` is returned as the root.

    Falls back to cwd when *filenames* is empty.

    Two ambiguous situations get an advisory pointing at ``--root``:

    1. **Walked up but stopped without a marker.** If we crossed at
       least one package level and stopped at a directory that has
       neither ``__init__.py`` nor a project-root marker
       (``pyproject.toml``, ``setup.py``, ``setup.cfg``), this layout is
       consistent with a top-level PEP 420 namespace package whose
       proper root is one level higher.

    2. **Started at a namespace subpackage.** If the walk never started
       — the common ancestor itself has no ``__init__.py`` — but the
       common ancestor's *parent* does, then the user has fed pyan a
       namespace subpackage's contents (no ``__init__.py``) without
       anchoring it to its containing package; the resulting module
       names will be bare basenames and any relative imports will fail.

    Auto-walking further (in either case) is unsafe — it could land on
    workspace directories like ``tests/`` or ``examples/`` sitting
    alongside a package within a project, or climb into a directory
    full of unrelated repositories.  See #128.
    """
    abspaths = [os.path.abspath(f) for f in filenames]
    if not abspaths:
        return os.getcwd()
    common = os.path.dirname(abspaths[0]) if len(abspaths) == 1 else os.path.commonpath(abspaths)
    # If commonpath landed on a file (single file, or all files share a name prefix),
    # step up to the containing directory.
    if not os.path.isdir(common):
        common = os.path.dirname(common)
    # Walk up while directory is a package (contains __init__.py).
    walked_up = False
    while os.path.isfile(os.path.join(common, "__init__.py")):
        parent = os.path.dirname(common)
        if parent == common:  # filesystem root
            break
        common = parent
        walked_up = True
    if walked_up and not _has_project_root_marker(common):
        logger.warning(
            f"infer_root stopped at {common!r}, which has neither __init__.py "
            f"nor a project-root marker (pyproject.toml, setup.py, setup.cfg). "
            f"If this is a top-level PEP 420 namespace package, the inferred "
            f"module names will be wrong; pass --root explicitly to point at "
            f"the namespace package's parent directory."
        )
    elif not walked_up:
        parent = os.path.dirname(common)
        if parent != common and os.path.isfile(os.path.join(parent, "__init__.py")):
            logger.warning(
                f"infer_root stopped at {common!r} without walking up: this "
                f"directory has no __init__.py, but its parent does. The "
                f"inputs may be the contents of a namespace subpackage; the "
                f"resulting module names will be bare basenames and relative "
                f"imports will fail. Either include the parent's __init__.py "
                f"in the input file list, or pass --root explicitly to point "
                f"at the project root."
            )
    return common


def _has_project_root_marker(directory):
    """Return True if *directory* contains any of the conventional
    project-root marker files (see :data:`_PROJECT_ROOT_MARKERS`)."""
    return any(
        os.path.isfile(os.path.join(directory, marker))
        for marker in _PROJECT_ROOT_MARKERS
    )


def warn_on_namespace_root_import(root, filenames, absolute_imports, diagnostic_logger):
    """Warn when imports suggest an inferred root is itself a namespace package."""
    root = os.path.abspath(root)
    name = os.path.basename(root)
    target = min((module for module in absolute_imports if module.split(".", 1)[0] == name), default=None)
    if target is None or not filenames or _has_project_root_marker(root):
        return
    # Use the original input paths, including skipped files: infer_root saw those too.
    # It already warns if it walked up, or started inside a regular package.
    common = os.path.commonpath([os.path.dirname(os.path.abspath(file)) for file in filenames])
    if common != root or os.path.isfile(os.path.join(os.path.dirname(root), "__init__.py")):
        return
    diagnostic_logger.warning(
        f"The inferred root {root!r} is also the top-level name in absolute import {target!r}. "
        f"If this is a top-level PEP 420 namespace package, the inferred module names may be wrong; "
        f"pass --root explicitly to point at the namespace package's parent directory."
    )


def head(lst):
    if len(lst):
        return lst[0]


def tail(lst):
    if len(lst) > 1:
        return lst[1:]
    else:
        return []


def get_module_name(filename, root: str = None):
    """Determine the full module name of a source file.

    When *root* is given, the module name is the dotted path from *root*
    to *filename* (with ``.py`` stripped).  This is the reliable mode —
    use :func:`infer_root` to obtain a suitable *root* from a set of
    source files.

    .. deprecated:: 2.2.2
        The *root* = ``None`` mode is **unreliable** and should not be
        used.  It walks up the directory tree using ``__init__.py`` as
        the only package marker, which **silently produces wrong names**
        for namespace packages (PEP 420 — directories without
        ``__init__.py``).  Always pass an explicit *root*.
    """
    if root is not None:
        # Normalise both to absolute so the comparison is reliable
        # regardless of whether the caller passed relative or absolute paths.
        filename = os.path.abspath(filename)
        root = os.path.abspath(root)

    if os.path.basename(filename) == "__init__.py":
        # init file means module name is directory name
        module_path = os.path.dirname(filename)
    else:
        # otherwise it is the filename without extension
        module_path = filename.removesuffix(".py")

    # find the module root - walk up the tree and check if it contains .py files - if yes. it is the new root
    directories = [(module_path, True)]
    if root is None:
        while directories[0][0] != os.path.dirname(directories[0][0]):
            potential_root = os.path.dirname(directories[0][0])
            # Check if potential_root is valid and exists before listing
            if not potential_root or not os.path.exists(potential_root) or not os.path.isdir(potential_root):
                break
            is_root = any(f == "__init__.py" for f in os.listdir(potential_root))
            directories.insert(0, (potential_root, is_root))

        # keep directories where itself or parent is root
        while not directories[0][1]:
            directories.pop(0)

    else:  # root is already known - just walk up until it is matched
        while directories[0][0] != root:
            potential_root = os.path.dirname(directories[0][0])
            if potential_root == directories[0][0]:
                # Hit filesystem root without matching — root is not an
                # ancestor of filename.  Fall back to what we have.
                break
            directories.insert(0, (potential_root, True))
        # The root directory itself is not part of the module name — it's
        # the directory from which module paths are resolved (like sys.path).
        if directories[0][0] == root:
            directories.pop(0)

    mod_name = ".".join([os.path.basename(f[0]) for f in directories])
    return mod_name


def resolve_import(*, current, target, level, logger=None):
    """Return the fully qualified name of *target* in a relative import.

    Resolves relative imports by stripping *level* trailing components
    from *current* (the importing module's fully qualified name), then
    appending *target*.

    This matches CPython's resolution against ``__package__``: both
    regular modules and ``__init__`` modules have their own name as
    the final component, so stripping one level always lands on the
    containing package — **provided** that ``__init__`` modules are
    named with the ``.__init__`` suffix (e.g. ``"pkg.sub.__init__"``).

    If *level* is 0 the import is absolute, so *target* is returned
    as-is.  An empty *target* (``from . import name`` — where each
    *name* is resolved separately) returns just the base package.

    If *level* exceeds the depth of *current* (relative import beyond
    the top-level package), an empty string is returned — this ensures
    the result won't accidentally match any real module name.

    See also:
        https://alex.dzyoba.com/blog/python-import/
        https://stackoverflow.com/questions/14132789/
    """
    if level < 0:
        raise ValueError(f"Relative import level must be >= 0, got {level}")
    if level == 0:
        return target
    base = current
    for _ in range(level):
        k = base.rfind(".")
        if k == -1:
            if logger:
                logger.error(
                    f"Relative import level {level} exceeds module depth of '{current}' "
                    f"(attempted relative import beyond top-level package)"
                )
            return ""
        base = base[:k]
    if target:
        return f"{base}.{target}" if base else target
    return base


def format_alias(x):
    """Return human-readable description of an ast.alias (used in Import and ImportFrom nodes)."""
    if not isinstance(x, ast.alias):
        raise TypeError(f"Can only format an ast.alias; got {type(x)}")

    if x.asname is not None:
        return f"{x.name} as {x.asname}"
    else:
        return f"{x.name}"


def get_ast_node_name(x):
    """Return human-readable name of ast.Attribute or ast.Name. Pass through anything else."""
    if isinstance(x, ast.Attribute):
        # x.value might also be an ast.Attribute (think "x.y.z")
        return f"{get_ast_node_name(x.value)}.{x.attr}"
    elif isinstance(x, ast.Name):
        return x.id
    else:
        return x


# Helper for handling binding forms.
def canonize_exprs(exprs):
    """Normalize ast.Tuple/ast.List to Python lists for uniform processing."""

    def process(expr):
        if isinstance(expr, (ast.Tuple, ast.List)):
            return expr.elts  # .elts is a Python tuple
        else:
            return [expr]

    if isinstance(exprs, (tuple, list)):
        return [process(expr) for expr in exprs]
    else:
        return process(exprs)


def resolve_method_resolution_order(class_base_nodes, logger):
    """Compute the method resolution order (MRO) for each of the analyzed classes.

    class_base_nodes: dict cls: [base1, base2, ..., baseN]
                      where dict and basej are all Node objects.
    """

    # https://en.wikipedia.org/wiki/C3_linearization#Description

    class LinearizationImpossible(Exception):
        pass

    from functools import reduce
    from operator import add

    def C3_find_good_head(heads, tails):  # find an element of heads which is not in any of the tails
        flat_tails = reduce(add, tails, [])  # flatten the outer level
        for hd in heads:
            if hd not in flat_tails:
                break
        else:  # no break only if there are cyclic dependencies.
            raise LinearizationImpossible(
                f"MRO linearization impossible; cyclic dependency detected. heads: {heads}, tails: {tails}"
            )
        return hd

    def remove_all(elt, lst):  # remove all occurrences of elt from lst, return a copy
        return [x for x in lst if x != elt]

    def remove_all_in(elt, lists):  # remove elt from all lists, return a copy
        return [remove_all(elt, lst) for lst in lists]

    def C3_merge(lists):
        out = []
        while True:
            logger.debug(f"MRO: C3 merge: out: {out}, lists: {lists}")
            heads = [head(lst) for lst in lists if head(lst) is not None]
            if not len(heads):
                break
            tails = [tail(lst) for lst in lists]
            logger.debug(f"MRO: C3 merge: heads: {heads}, tails: {tails}")
            hd = C3_find_good_head(heads, tails)
            logger.debug(f"MRO: C3 merge: chose head {hd}")
            out.append(hd)
            lists = remove_all_in(hd, lists)
        return out

    mro = {}  # result
    try:
        memo = {}  # caching/memoization

        def C3_linearize(node):
            logger.debug(f"MRO: C3 linearizing {node}")
            seen.add(node)
            if node not in memo:
                #  unknown class                     or no ancestors
                if node not in class_base_nodes or not len(class_base_nodes[node]):
                    memo[node] = [node]
                else:  # known and has ancestors
                    lists = []
                    # linearization of parents...
                    for baseclass_node in class_base_nodes[node]:
                        if baseclass_node not in seen:
                            lists.append(C3_linearize(baseclass_node))
                    # ...and the parents themselves (in the order they appear in the ClassDef)
                    logger.debug(f"MRO: parents of {node}: {class_base_nodes[node]}")
                    lists.append(class_base_nodes[node])
                    logger.debug(f"MRO: C3 merging {lists}")
                    memo[node] = [node] + C3_merge(lists)
            logger.debug(f"MRO: C3 linearized {node}, result {memo[node]}")
            return memo[node]

        for node in class_base_nodes:
            logger.debug(f"MRO: analyzing class {node}")
            seen = set()  # break cycles (separately for each class we start from)
            mro[node] = C3_linearize(node)
    except LinearizationImpossible as e:
        logger.error(e)

        # generic fallback: depth-first search of lists of ancestors
        #
        # (so that we can try to draw *something* if the code to be
        #  analyzed is so badly formed that the MRO algorithm fails)

        memo = {}  # caching/memoization

        def lookup_bases_recursive(node):
            seen.add(node)
            if node not in memo:
                out = [node]  # first look up in obj itself...
                if node in class_base_nodes:  # known class?
                    for baseclass_node in class_base_nodes[node]:  # ...then in its bases
                        if baseclass_node not in seen:
                            out.append(baseclass_node)
                            out.extend(lookup_bases_recursive(baseclass_node))
                memo[node] = out
            return memo[node]

        mro = {}
        for node in class_base_nodes:
            logger.debug(f"MRO: generic fallback: analyzing class {node}")
            seen = set()  # break cycles (separately for each class we start from)
            mro[node] = lookup_bases_recursive(node)

    return mro


class UnresolvedSuperCallError(Exception):
    """For specifically signaling an unresolved super()."""

    pass


class Scope:
    """Adaptor that makes scopes look somewhat like those from the Python 2
    compiler module, as far as Pyan's CallGraphVisitor is concerned."""

    def __init__(self, table, marker_prefix=None):
        """table: SymTable instance from symtable.symtable()

        marker_prefix: names starting with this are left out. They are the markers
        `pyan.anonscopes` tags the source with to tell its tables apart.
        """
        name = normalize_symtable_scope_name(table.get_name())
        if name == "top":
            name = ""  # Pyan defines the top level as anonymous
        self.name = name
        self.type = table.get_type()  # useful for __repr__()
        symbols = [sym for sym in table.get_symbols()
                   if marker_prefix is None or not sym.get_name().startswith(marker_prefix)]
        self.defs = dict.fromkeys(sym.get_name() for sym in symbols)  # name:assigned_value
        # Pure locals: assigned in this scope, not free/global/imported.
        # Used by visit_Name to skip UNKNOWN node creation for unresolved locals.
        self.locals = {sym.get_name() for sym in symbols
                       if sym.is_assigned() and not sym.is_imported()
                       and not sym.is_global() and not sym.is_free()}

    @classmethod
    def from_names(cls, name, identifiers):
        """Create a synthetic scope for inlined comprehensions (Python 3.12+, PEP 709).

        On 3.12+, symtable no longer reports comprehension scopes as children.
        This creates a minimal scope containing only the specified identifiers,
        preserving variable isolation during analysis.
        """
        sc = cls.__new__(cls)
        sc.name = name
        sc.type = "function"
        sc.defs = dict.fromkeys(identifiers)
        sc.locals = set(identifiers)  # comprehension variables are all locals
        return sc

    def __repr__(self):
        return f"<Scope: {self.type} {self.name}>"


# A context manager, sort of a friend of CallGraphVisitor (depends on implementation details)
class ExecuteInInnerScope:
    """Execute a code block with the scope stack augmented with an inner scope.

    Used to analyze lambda, listcomp et al. The scope must still be present in
    analyzer.scopes.

    !!!
    Will add a defines edge from the current namespace to the inner scope,
    marking both nodes as defined.
    !!!

    Use as a context manager::

        with ExecuteInInnerScope(analyzer, "lambda") as scope_ctx:
            # scope_ctx.inner_ns is the fully qualified inner namespace name (str),
            # available immediately on entry.
            ...
        # scope_ctx.inner_scope_node is the Node for the inner scope,
        # available after exit.
    """

    def __init__(self, analyzer, scopename):
        """analyzer: CallGraphVisitor instance
        scopename: name of the inner scope"""
        self.analyzer = analyzer
        self.scopename = scopename

    def __enter__(self):
        # The inner scopes pollute the graph too much; we will need to collapse
        # them in postprocessing. However, we must use them during analysis to
        # follow the Python 3 scoping rules correctly.

        analyzer = self.analyzer
        scopename = self.scopename

        analyzer.name_stack.append(scopename)
        inner_ns = analyzer.get_node_of_current_namespace().get_name()
        if inner_ns not in analyzer.scopes:
            # Every scope is registered before the walk, from `symtable` or, for a
            # comprehension inlined by PEP 709, by the visitor just before entering
            # it. A miss is a bug, and should be loud rather than papered over with
            # an empty scope.
            analyzer.name_stack.pop()
            raise ValueError(f"Unknown scope '{inner_ns}'")
        analyzer.scope_stack.append(analyzer.scopes[inner_ns])
        analyzer.context_stack.append(scopename)

        self.inner_ns = inner_ns
        return self

    def __exit__(self, errtype, errvalue, traceback):
        # TODO: do we need some error handling here?
        analyzer = self.analyzer
        scopename = self.scopename

        analyzer.context_stack.pop()
        analyzer.scope_stack.pop()
        analyzer.name_stack.pop()

        # Add a defines edge, which will mark the inner scope as defined,
        # allowing any uses to other objects from inside the lambda/listcomp/etc.
        # body to be visualized.
        #
        # All inner scopes of the same scopename (lambda, listcomp, ...) in the
        # current ns will be grouped into a single node, as they have no name.
        # We create a scope marker node that has no associated AST node,
        # as it does not represent any unique AST node.
        from_node = analyzer.get_node_of_current_namespace()
        ns = from_node.get_name()
        to_node = analyzer.get_node(ns, scopename, None, flavor=Flavor.SCOPE)
        if analyzer.add_defines_edge(from_node, to_node):
            analyzer.logger.info(f"Def from {from_node} to {scopename} {to_node}")
        self.inner_scope_node = to_node  # Available to callers via `with ... as scope_ctx:`.

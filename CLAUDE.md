# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What is Pyan3

Static call graph generator for Python 3. Takes one or more Python source files, performs superficial static analysis, and constructs a directed graph of how objects define or use each other. GPL-2.0-or-later.

Two analysis modes:
- **Call graph** (`create_callgraph`): function/method/class-level edges (defines + uses).
- **Module graph** (`create_modulegraph`): module-level import dependencies with cycle detection.

Single dependency: `jinja2` (used only for HTML output). Optional: `sphinx`/`docutils` for the Sphinx extension.

## Build and Development

Uses PDM with `pdm-backend`. Python 3.10–3.14. Linter is ruff.

```bash
pdm install              # creates .venv/, installs pyan3 and dev deps
```

Prefix commands with `pdm run` if the venv is not active.

Version is defined in `pyan/__init__.py` (`__version__`), read by PDM via `[tool.pdm.version]` in `pyproject.toml`. Tag format: `vX.Y.Z`.

Entry point: `pyan3` CLI.

### Running Tests

```bash
pytest                   # runs all tests (pytest.ini options are in `[tool.pytest.ini_options]`)
```

Tests in `tests/` are organized by concern:

- **Syntax/feature coverage**, one file per cluster: `test_classes.py` (decorators, inheritance, super, class constants), `test_functions.py` (lambdas, closures, defaults, signature annotations), `test_iteration.py` (for, async-for, comprehensions, iter protocol), `test_async_context.py`, `test_match.py`, `test_assignments.py` (walrus, chained assign, star unpacking, AnnAssign), `test_imports.py`, `test_type_params.py` (PEP 695: type aliases + generics), `test_misc.py` (del, nested attr, builtins).
- **Feature-specific concerns**: `test_namespace_objects.py` (NAME-Node-ification + NAMESPACE_OBJECT overlay, #129), `test_query_api.py` (direction / find_paths / filter_by_depth), `test_subsumption.py` (redundant-edge culling, #140), `test_grouping.py` (module nodes and `<module>` under clustering, #140), `test_anon_scope_numbering.py` (the walk must number lambdas in `symtable`'s order, #142), `test_invalid_sources.py` (a file that does not compile is skipped with a warning).
- **Other**: `test_modvis.py` (module graph), `test_writers.py` (output formats), `test_analyzer.py` (low-level helpers), `test_regressions.py`, `test_sphinx.py`, `test_coverage.py` (coverage gap tests), `test_exclude.py`, `test_from_sources.py`.

Version-specific source fixtures live in `tests/test_code_312/` (3.12+ syntax).

### CI

GitHub Actions: test matrix across 3.10–3.15 on Linux plus macOS and Windows on 3.14 (`.github/workflows/ci.yml`), coverage on 3.14 via Codecov (`.github/workflows/coverage.yml`).

**This repo tests its documentation.** `tests/test_docs.py` runs `spiritlevel` under `pytest`, so it runs in CI: every tracked Markdown file's links must resolve (anchors, links to files, nothing leaving the repository), and the README's table of contents must list every heading, in document order — set by `complete-toc` in `[tool.spiritlevel.links]` in `pyproject.toml`. So a push touching **any tracked Markdown** can fail CI on its content alone; watch it. `spiritlevel links` runs the same check from the command line.

### Linting

```bash
# ruff (configured in pyproject.toml)
ruff check .
# continuation-line indentation, which ruff does not check; the exact command is in .github/workflows/ci.yml
python -m pycodestyle --select=E121,E122,E123,E124,E125,E128,E129,E131 --exclude=... .
# whether both of the above still catch what CI relies on them for
python scripts/check_lint_canary.py
```

CI runs all three. The canary lints `scripts/lint_canary_fixture.py`, a file of deliberate violations excluded from the other two, using the commands it reads out of `ci.yml`; when the CI lint steps change, its `EXPECTED` codes may need to follow.

Legacy `flake8rc` also present (used by Emacs flycheck, not CI).

## Architecture

### Pipeline: Source → Graph → Output

```
source files → CallGraphVisitor (analyzer.py) → Node graph → VisualGraph (visgraph.py) → Writer (writers.py) → output
```

### Modules

- **`analyzer.py`** (~2390 lines) — The core: `CallGraphVisitor`, an `ast.NodeVisitor` subclass. Two-pass analysis:
  - Pass 1: visit all files, collect definitions, uses, scopes, class bases.
  - Between passes: resolve base classes → compute MRO.
  - Pass 2: visit all files again, resolving forward references using pass-1 knowledge.
  - Postprocess: thin orchestrator method delegating to `pyan.postprocessor.postprocess`.
  - State: `self.graph` is a `CallGraph` (see `callgraph.py`); `self.nodes`, `self.defines_edges`, `self.uses_edges`, `self.module_to_filename` are properties read/written through the graph.
  - Query API: `filter()`, `filter_by_depth()`, `find_paths()`, `format_paths()`, `get_related_nodes()` are thin shims that delegate to `self.graph`.
  - Pattern recognizers (#129) live in `pyan.recognizers`; the visitor calls them from `visit_Call` and `_bind_target`.

- **`callgraph.py`** (~340 lines) — `CallGraph` class: graph state container (`nodes`, `defines_edges`, `uses_edges`, `module_to_filename`) plus the post-analysis query API (`filter`, `filter_by_depth`, `get_related_nodes`, `find_paths`, `format_paths`) and the canonical `get_node` get-or-create primitive. The visitor mutates a CallGraph in place during analysis; callers query it afterwards.

- **`postprocessor.py`** (~340 lines) — Postprocessing pipeline that runs after the two visitor passes. `postprocess(visitor, cull_subsumed_edges=True)` is the orchestrator (fixed pipeline order: `resolve_imports` → `contract_nonexistents` → `expand_unknowns` → `collapse_inner` → `cull_subsumed`). Each stage is a free function taking the visitor: `resolve_imports` (remap IMPORTEDITEM → real targets), `contract_nonexistents` (unresolved → `*.name` wildcards), `expand_unknowns` (wildcards → real targets, import-aware per #88), `collapse_inner` (fold lambdas / comprehensions back into their parent Node), `cull_subsumed` (drop uses edges a more specific edge already conveys, #140 — see below).
  - **Subsumption (#140)**: a uses edge `S → T` is dropped when `S` is a module and something *in its own file* also uses `T`, or when `T` is a module and `S` also uses something under it. Only a module narrows, and only one end per test. Both restrictions are load-bearing: narrowing a class on the target side would delete constructor calls (`f → Thing` alongside `f → Thing.method`), and narrowing both ends at once accepts an unrelated edge inside a subpackage as evidence for a package's own import. Narrowing the source reaches only same-file members, because a package's dotted-name descendants are separate files. Gated by `cull_subsumed_edges` (CLI: `--keep-subsumed-edges`); tests that assert on *import resolution* need it off, since culling removes their observation point — hence the `callgraph_raw` fixture in `tests/test_analyzer.py`.

- **`anonscopes.py`** (~200 lines) — Names the lambdas and comprehensions of a module and finds each one's `symtable` table (#142); see *Anonymous scopes* under Key Design Decisions. `plan_anonymous_scopes` returns a `ScopePlan`, computed once per file and shared by both passes; `scope_key` identifies a node in it by type and source span, which works across the separate parse each pass makes.

- **`recognizers.py`** (~310 lines) — Pattern recognizers for the NAMESPACE_OBJECT overlay (#129). Three public entry points called from the visitor: `maybe_register_name_literal` (track string-literal name bindings — input for `setattr` recognition), `maybe_register_namespace_object` (recognize `LHS = constructor(**kwargs)` against the namespace-constructor registry, upgrade the LHS Node's flavor and populate its scope), `maybe_register_setattr_call` (recognize `setattr(obj, "name", value)` on a NAMESPACE_OBJECT target). All take the visitor as the first positional argument.

- **`anutils.py`** (~560 lines) — Analyzer utilities:
  - `Scope` — Tracks names, bindings, and scope type (module/class/function/comprehension). Built from `symtable` analysis. Has `defs` dict mapping names to `Node` or `None`.
  - `ExecuteInInnerScope` — Context manager for entering/leaving scopes during analysis.
  - `get_module_name`, `format_alias`, `get_ast_node_name`, `canonize_exprs` — AST helpers.
  - `resolve_method_resolution_order` — C3 linearization for class hierarchies.
  - `expand_sources` — Expands directories to `**/*.py` globs.

- **`node.py`** (~185 lines) — `Node` class and `Flavor` enum. A `Node` represents one named entity in the analyzed code (function, class, method, module, namespace, etc.). Has `namespace`, `name`, `flavor`, `defined`, and associated AST node. The `Flavor` enum distinguishes: `MODULE`, `CLASS`, `FUNCTION`, `METHOD`, `STATICMETHOD`, `CLASSMETHOD`, `NAME`, `ATTRIBUTE`, `IMPORTEDITEM`, `NAMESPACE`, `UNKNOWN`, `UNSPECIFIED`.

- **`visgraph.py`** (~270 lines) — `VisualGraph`: format-agnostic output graph. Filters edges (defines/uses), groups by namespace, applies coloring (HSL: hue = file, lightness = nesting depth). `Colorizer` handles the HSL assignment.
  - **Module nodes when grouped (#140)**: the cluster *is* the module, so every module node is drawn inside a cluster of its own, labelled `<module>` (CPython's name for the module-level code object), and its defines edges into that cluster are suppressed — the box already states containment. A module whose body has no uses edges either way isn't drawn *unless* it is the only node its box would hold — an empty cluster is not drawn at all (a subgraph is opened only when a node lands in it, and GraphViz discards an empty one it is handed), so the module would go missing entirely. `grouping_namespace()` is what redirects a module node into its own cluster instead of its parent's; note module Nodes have `namespace == ""` and carry the full dotted path as `name`. All of this is gated on `grouped` (and off for `module_level`, where every node is a module and relabelling them all `<module>` would rename the whole graph to one word); ungrouped output is untouched.

- **`writers.py`** (~360 lines) — Output format writers, all subclassing `Writer`:
  - `DotWriter` — GraphViz DOT format (identifiers quoted for safety).
  - `SVGWriter(DotWriter)` — Pipes DOT through `dot` to produce SVG.
  - `HTMLWriter(SVGWriter)` — Interactive HTML (embeds SVG via Jinja2 template `callgraph.html`).
  - `TgfWriter` — Trivial Graph Format (for yEd).
  - `YedWriter` — yEd GraphML.
  - `TextWriter` — Plain-text dependency list.

- **`modvis.py`** (~620 lines) — Module-level import analysis. `ImportVisitor` (separate `ast.NodeVisitor`) finds import statements. `create_modulegraph()` builds a module dependency graph. Includes import cycle detection. A package's `__init__` is drawn as the package, under the name `pkg`, unless `with_init` asks for it separately as `pkg.__init__` — see `prepare_graph`, which is also where the speculative `<prefix>.__init__` dependencies get filtered out. Can also be run as a CLI mode via `pyan3 --module-level`.
  - **`detect_cycles` reads `self.modules` directly**, not the prepared graph, so its report names a package `pkg.__init__` where the graph says `pkg`, and it counts the speculative implicit-init dependencies as edges. Deliberate for the counting — the docstring explains why those cycles are usually harmless — but the naming mismatch is not, and is tracked in `TODO_DEFERRED.md`.

- **`main.py`** (~525 lines) — CLI entry point and `create_callgraph()` API. Argument parsing, source expansion, output format dispatch. Supports `--depth`, `--direction`, `--concentrate`, `--paths-from`/`--paths-to`, `--graphviz-layout`, `--dot-ranksep`.

- **`sphinx.py`** (~170 lines) — Sphinx extension providing `.. callgraph::` directive for embedding call graphs in documentation.

- **`callgraph.html`** — Jinja2 template for interactive HTML output (pan/zoom SVG viewer).

### Key Design Decisions

**Two-pass analysis**: Forward references are common in Python (function A calls function B defined later in the file). Pass 1 collects everything; pass 2 resolves references that couldn't be resolved in pass 1. Base class resolution happens between passes so that inherited methods are available in pass 2.

**Scope tracking via `symtable`**: The analyzer uses Python's own `symtable` module to determine scope structure, then builds `Scope` objects that track name bindings during the visitor walk. This is more reliable than trying to reimplement Python's scoping rules. **3.12+ caveat**: PEP 709 inlines comprehensions, so `symtable` no longer reports them as child scopes. The analyzer works around this by creating synthetic scopes via `Scope.from_names()`, populated with iteration target names extracted from the AST. This preserves variable isolation, and each comprehension gets a scope of its own (#110).

**Node naming**: Nodes are named by their fully qualified dotted path (e.g. `module.Class.method`). The `name_stack` tracks the current namespace context during the walk.

**Anonymous scopes are named in two dotted pieces** (`lambda.0`, `listcomp.1`), which makes the dotted path ambiguous to naive splitting — `get_parent_node` has to recognize a trailing `<kind>.<index>` pair rather than `rsplit(".", 1)`. The names, and which `symtable` table each scope gets, are decided in one place, `pyan.anonscopes`: it tags every lambda, comprehension, function and class with a marker name, runs `symtable` on the tagged source, and reads off which table holds which marker. `analyze_scopes` registers the anonymous tables under those names and `_next_anon_scope_name` looks them up, so the two cannot disagree (#142). Numbering is per kind within the namespace the visitor walks a scope in — which is pyan's model, not Python's: `_inner_parts` mirrors where the visitor puts annotations and class bases, and must change with it. The order is `symtable`'s where there is a table (the compiler's order, so a function's defaults come before its decorators), and reading order where there is none — a comprehension inlined by PEP 709 on 3.12+, whose scope `analyze_comprehension` synthesizes. Counting only what the visitor walks in that namespace keeps names the same across Python versions. The numbering applies at every nesting depth — a lambda in a lambda is `lambda.0.lambda.0`. Any other scope missing at lookup is a bug, and `ExecuteInInnerScope` fails loudly on it.

**"Node" terminology overload**: The codebase uses "node" for three different things: AST nodes (`ast.AST`), analysis graph nodes (`Node` class), and visualization output nodes. This is a known issue (D14 in `TODO_DEFERRED.md`).

**Wildcard resolution**: When a name can't be resolved, it becomes `*.name` (a wildcard). Postprocessing resolves imports first, contracts unresolved references to wildcards, then expands wildcards — but only to targets whose module is actually imported by the source (import-aware expansion, #88). Import tracking is per-namespace via `namespace_imports` dict, so function-level imports don't leak to sibling functions.

**Default values**: Visited in the enclosing scope (`_visit_function_defaults`), bound inside the function scope (`_bind_function_defaults`), for a lambda as for a def. This matches Python's evaluation semantics. Annotations are visited inside the function scope (deliberate pragmatic choice — see rationale comment in the code).

## Existing Reference Files

- `DESIGN-NOTES.md` — Future directions: edge confidence scoring, wildcard improvements, type inference.
- `TODO_DEFERRED.md` — Detailed descriptions of all deferred work items.

## Code Conventions

- **Line width**: 120 characters (configured in ruff).
- **Python version**: 3.10+ (uses `match` statements, `type` aliases in test code).
- **No external deps** beyond `jinja2` (HTML output only).
- **Test code organization**: version-specific syntax tests go in separate directories (e.g. `tests/test_code_312/`) to avoid `SyntaxError` on older Pythons.
- **Lint suppression**: see global coding style rules. In this codebase, SIM102 is suppressed where nested `if` carries semantic meaning (e.g. guard + side-effect in `analyzer.py`).

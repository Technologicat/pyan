# Changelog

## 2.10.1 (in progress)

*No user-visible changes yet.*


---

## 2.10.0 (14 December 2026) — *Prime meridian*

### New

- **`pyan.anutils.warn_on_namespace_root_import`**: the check behind the namespace-package warning below, as public API.

### Fixed

- **Analyzing the files of a top-level PEP 420 namespace package now warns that the module names may be wrong** ([#139](https://github.com/Technologicat/pyan/issues/139)).
  - With the root inferred, the package directory itself became the root, so modules got bare names, imports of the package matched nothing, and the graph came out silently wrong — typically empty.
  - The warning fires when an absolute import names the directory chosen as root, and suggests `--root`. The output itself is unchanged.


---

## 2.9.0 (6 October 2026) — *Toponymy*

### Changed

- **A file Python would not compile is now left out with a warning, instead of aborting the whole run.**
  - The warning names the file and line, and the rest of the files are analyzed as usual.
  - Besides syntax errors, this covers scoping errors such as a `nonlocal` after an assignment, which code using syntactic macros can contain before expansion.
  - `--module-level` skips only what does not parse, since it does not check scopes.

### Fixed

- **Calls and names inside an assignment target are now recorded as uses.**
  - In `table[slot()] = 1` and `make().attr = 2`, the calls to `slot` and `make` were missing from the graph, as was the read of `table`.

- **Lambdas and comprehensions are now always analyzed in their own scopes** ([#142](https://github.com/Technologicat/pyan/issues/142)).
  - Wherever pyan met two lambdas in a different order than Python does, they could trade scopes. A nested lambda then aborted the run with `ValueError: Unknown scope`, as in the reported `x.do(lambda: ...).do(lambda a: a.do(lambda: ...))`.
  - Affected: method chains, assignments with a lambda on both sides of the `=`, a lambda among a function's defaults and another in its decorator, a lambda default of a lambda, and lambdas in annotations and class bases.
  - Without a nested lambda nothing crashed, but on Python 3.12+ a lambda following a comprehension that held one could share that lambda's scope, and pick up its parameters.


---

## 2.8.1 (22 August 2026)

### Fixed

- **`--module-level` no longer drops every dependency on a package itself.** A package's `__init__.py` was registered under the name `pkg.__init__`, while `import pkg` records a dependency on `pkg` — so the edge pointed at a module that, as far as the graph was concerned, did not exist, and was discarded without a warning. Both directions went: a module importing a name re-exported from `pkg/__init__.py` showed no dependency at all, and the package's own imports vanished with the node they started from.
  - The `__init__` is now drawn as the package, under the name `pkg`. `--init` still draws it separately as `pkg.__init__`, together with the implicit dependency every module under the package has on it — which is what the default omits, and what it was trying to omit all along.
  - An `__init__.py` naming its own package — `from harbor import quay`, written in `harbor/__init__.py` — resolves to the module the import is written in, and draws nothing. A module does not depend on itself.
  - Still missed: `from . import thing`, where `thing` is a name defined in `__init__.py` rather than a submodule. Recorded in `TODO_DEFERRED.md`, along with the cycle report naming a package `pkg.__init__` where the graph now says `pkg`.

- **Ungrouped output now names a module by its dotted path.** `--module-level` labelled modules with their short name, so in a project with several packages holding a `utils` or an `app`, distinct modules printed identically and `--text` ran their entries together as though they were one. Grouped output was unaffected, the cluster title supplying the package; so was the call graph, which builds module nodes with the whole path in the name. That is now the form both use.

- **A misspelled option is now an error instead of being ignored.** Filenames are whatever the argument parser does not claim, so `--with-init` — a plausible misspelling of `--init` — was taken for a glob, matched nothing, and left pyan running with the setting the user was trying to change. Both the call graph and `--module-level` were affected. A glob matching no files is likewise an error in `--module-level` now, as it already was for the call graph.

- **[What the graph leaves out](README.md#what-the-graph-leaves-out) now describes grouped output correctly, and gives an example of each rule.** Every module is drawn as a box under `--grouped`; the README said a module without members stays a plain node, which it does not — an empty `__init__.py` gets a box holding `<module>` alone. Only the first of the culling rules came with an example, so the rest have one now.
  - It also warns that folding a lambda or comprehension into its enclosing function hides a scope boundary Python really has, so a call made inside one cannot be told from a call in the function body. Name resolution is unaffected — a lambda parameter or comprehension target shadows the enclosing binding, as it should.


---

## 2.8.0 (21 August 2026) — *Ground truth*

### New

- **A parameter's type annotation is now treated as its type**, so `def f(obj: Thing): obj.method()` draws an edge to `Thing.method`. A local already behaved this way — `thing = Thing(); thing.method()` always resolved — and an annotation is the one place a codebase states the type on purpose, which left the asymmetry hard to defend.
  - It is a static reading, and the value that arrives may be an overriding subclass. `--ignore-parameter-annotations` restores the previous behaviour, as does `use_parameter_annotations=False` in `create_callgraph()` and `CallGraphVisitor`.
  - Classes and modules bind — for both, the scope pyan resolves attributes against *is* the attribute namespace. A string annotation, `Optional[X]`, or a union resolves to nothing.
  - `*args` / `**kwargs` do not bind, being a tuple and a dict, but subscripting either does — `items[0]` for `*items: Thing`, `opts["k"]` for `**opts: Thing` — since one element is what the annotation describes.

### Fixed

- **Reading a module-level constant now reaches the constant, not its type.** `LIMIT = 42` bound the name to a Node standing for `int`, so a read drew an edge to `int` — never drawn, builtins not being in the analyzed set — and the constant, referenced by nothing, was dropped as unused. Most visibly this swallowed enum members: `Color.RED` is a name bound to a literal, so every member access resolved to `str`. Container constants were already correct, a dict or list literal having never bound a type.

- **A lambda inside a lambda no longer aborts the analysis.** The inner scope was registered under a name the visitor never asks for, so any file containing one failed with `ValueError: Unknown scope`, taking the whole run with it — a single occurrence in a 328-file project meant no graph at all. The shape is ordinary: a test stub whose lambda builds an object from another lambda.
  - The same crash hit a lambda inside a comprehension on Python 3.12+, where PEP 709 stops `symtable` reporting the comprehension's table and moves the lambda's up to the enclosing function.
- **Calls made from a nested lambda or comprehension now reach the enclosing function.** Folding an anonymous scope into its parent looked the parent up by splitting the namespace at its last dot — but an anonymous scope is named in two dotted pieces (`lambda.0`), so for anything nested the call was folded onto a node nothing else referenced and vanished from the graph. A function whose only call to `helper` went through two levels of lambda appeared to call nothing.

- **A call to an overridden method is no longer dropped when the caller also calls the base version.** A postprocessing stage removed the *more specific* of two same-named uses edges whenever one class inherited the other, deleting a real call site: a function calling both `ASTMarker(...)` and a locally defined `Tagged(ASTMarker)` lost its edge to `Tagged.__init__`. Attribute lookup returns one target per call site, and the stage excluded wildcards by construction, so it could never reach the ambiguous case it was written for — it has been removed.

### Changed

- **Analyzing a large project is much faster** — 49s to 16s on a 94k-line, 328-file codebase, with byte-identical output. In the analyzer, what was a linear scan over the whole graph is now an O(1) table lookup.

- **Uses edges that a more specific edge already conveys are now dropped.** A bare `import` produces a uses edge whether or not the name is ever referenced, so a module node accumulated one per imported name — and in a graph that also shows functions, each ran parallel to the edges of the functions using it, from a node drawn right beside them. Two shapes are culled: a module's edge to a target that a function or class *defined in that same module* also uses, and a module's edge to another module it also reaches into. Only *uses* edges — a module's `defines` edges to its own functions are never affected. (#140)
  - Edges that nothing else records are kept — a module-level use no function reproduces (`router = make_router()`), and an import whose name is never referenced.
  - A module-level view is unaffected: under `--depth 0` the finer edge collapses back onto the same pair, so no dependency disappears.
  - `--keep-subsumed-edges` restores the raw edge set, as does `cull_subsumed_edges=False` in `create_callgraph()` and `CallGraphVisitor`.

- **A grouped graph no longer draws each module twice.** Under `--grouped` / `--nested-groups`, a module with members was drawn both as the cluster holding them and as an ellipse beside it carrying the same label. The cluster is the module, so the node now sits inside it, labelled `<module>` after the module-level code object CPython names the same way. (#140)
  - Every module is drawn as a box, whether or not it has members, so a module's appearance no longer depends on its contents. A package with an empty `__init__.py` gets a box holding `<module>` alone.
  - `<module>` itself appears where the module body uses something, where something uses the module, or where it is the only node its box would hold. A module that merely contains definitions is left to its members.
  - A module's defines edges to its own members are no longer drawn either, the box having already said it.
  - Ungrouped output is unchanged: module nodes keep their dotted names and their defines edges, which are then the only indication of what contains what.

- **The rules governing what pyan omits from a graph are now documented**, under [What the graph leaves out](README.md#what-the-graph-leaves-out) in the README.


---

## 2.7.0 (17 August 2026) — *Triangulation*

### Fixed

- **pyan now runs on Python 3.15.** Two unrelated breakages, both in how the analyzer reads the interpreter's own structures rather than in any one language feature.
  - `symtable` renamed the anonymous scopes it reports so they agree with the corresponding code objects: `lambda` became `<lambda>`, `genexpr` became `<genexpr>`. pyan looked them up under the old names, so **any** module containing a lambda failed with `ValueError: Unknown scope`. Scope names in the output are unchanged (still `mymodule.make_adder.lambda.0`), so a project's call graph does not depend on which Python generated it.
  - Dict-comprehension unpacking (`{**mapping for x in xs}`, new in 3.15) parses to a `DictComp` whose `value` field is `None`, and the analyzer visited that field unconditionally — so analyzing a codebase containing one raised `AttributeError`. Starred comprehension elements (`[*items for item in ...]`) and lazy imports (`lazy import x`) needed no change.

### Changed

- **`requires-python` now declares an upper bound, `>=3.10,<3.16`.** pyan reads the AST and symbol table directly, so a new Python release can break it in ways a version-agnostic package never sees — as 3.15 did, twice. The ceiling means a future Python has to be tested and released for, rather than silently installed onto.


---

## 2.6.2 (14 July 2026)

### Fixed

- **`--module-level` no longer drops modules that import nothing, along with every edge into them.** A module with no `import` statements was never registered in the analyzed set, so it received no node — and `prepare_graph` then discarded each dependency edge pointing at it, with no warning. Leaf modules (constants, small helpers, plain dataclass definitions) are exactly that shape, so a module dependency graph could omit real dependencies while looking perfectly clean. The call-graph mode was unaffected. (#138)


---

## 2.6.1 (29 June 2026)

### Fixed

- **Wildcard expansion no longer invents false edges to same-named definitions in the same module.** An attribute call on an imported-but-unanalyzed module (e.g. `othermod.cache()`) fell back to a `*.cache` wildcard, which `expand_unknowns` then bound to any same-named definition whose module counts as imported — and since a module always "imports" itself, it wired a spurious edge to a local `cache()`. Expansion now fires only when the name actually appears as a bare reference in the source scope, so attribute accesses no longer leak into unrelated same-name functions. (#134)


---

## 2.6.0 (30 April 2026) — *Cadastre*

### New features

- **Module-level name bindings now produce graph Nodes.** Every module-level assignment (e.g. `CONSTANT = 42`, `LOGGER = logging.getLogger(__name__)`, `store = _NS()`) creates a defined `Flavor.NAME` Node at the bound dotted path. `from mymod import x` now resolves to the actual binding instead of contracting to a wildcard, and the #127 attribute-fallback lands on the specific binding rather than climbing all the way to the enclosing module. Function-locals are unchanged — they stay as scope-only bindings to keep the graph readable. Edgeless NAME Nodes (module constants nobody imports) are suppressed from the rendered output by default; they remain in the analyzer's graph for cross-module resolution.
- **Namespace-style modules now resolve attribute access to the kwarg's target.** When the rhs of a binding is `Call(func=...)` whose resolved import origin is in the built-in registry (`unpythonic.env.env`, top-level re-export `unpythonic.env`, `types.SimpleNamespace`, `argparse.Namespace`), the LHS is upgraded to `Flavor.NAMESPACE_OBJECT` and its scope is populated with the call's keyword arguments. External `config.thingy` resolves directly to whatever was passed as `thingy=`, bypassing the #127 module-level fallback. Recognised at all four binding sites: `config = env(...)`, `config: Env = env(...)`, walrus `(config := env(...))`, and `with env(...) as config:`. Staged form `config = env(); config.a = baa` is also covered (later attribute writes populate the namespace's scope through the existing `set_attribute` machinery). `setattr(config, name, value)` writes are recognised when *name* is a string literal, a name bound to a string literal in any scope reachable from the call site, or an imported name resolving to a string literal in another module. (#129)
- **`--namespace-constructor FQN`** registers an extra namespace-constructor beyond the built-in registry (e.g. `--namespace-constructor mylib.MyNamespace`). Repeatable, or comma-separated. Threaded through to the `create_callgraph` API as `namespace_constructors=[...]`. Supplying the option emits a one-shot stderr nudge inviting the user to file an issue if their constructor is reasonably common, so the built-in registry can grow from observed real-world use. (#129)

### Bug fixes

- **Cross-module attribute reads on namespace-style modules now produce uses edges.** A module whose public surface is a runtime-built object (`SimpleNamespace`, `unpythonic.env.env`, a small `class _NS: pass; store = _NS()` shim) used to appear as an isolated node even when it was central to the subsystem — every `store.dataset` access landed on a synthetic ATTRIBUTE node that visgraph dropped as undefined. The analyzer now also emits an edge to the immediate defined parent of the obj (typically the exporting module) when the attribute itself can't be resolved. Symmetric for attribute writes (`store.flag = value`). One-level only — does not climb through unanalyzed packages, and within-scope self-references are suppressed (a method reading an undefined attribute on its own class, or a function reading module-level state in its own module, is just normal scoping). Generalizes the existing class-fallback (Enum members, class constants) introduced in 2.4.0. (#127)
- **Advisory when `infer_root` may have misidentified the package root.** Two ambiguous situations now emit a warning suggesting `--root`: (1) inference walked up at least one package level and stopped at a directory that has neither `__init__.py` nor a project-root marker (`pyproject.toml`, `setup.py`, `setup.cfg`) — consistent with a top-level PEP 420 namespace package; (2) inference didn't walk up at all but the input directory's parent has `__init__.py` — consistent with the user feeding pyan the contents of a namespace subpackage (e.g. `pyan3 pkg/sub_ns/*.py` where `sub_ns/` has no `__init__.py`), which would otherwise silently produce bare module names and broken relative imports. Auto-walking further is unsafe — the same filesystem shapes also occur for workspace directories like `tests/` or `examples/` — so the choice is left to the user. The `--root` help text now also mentions the namespace-package case explicitly. (#128)

### Internal

- **`analyzer.py` decomposed.** Graph state and post-analysis query API extracted to `pyan.callgraph`; postprocessing pipeline to `pyan.postprocessor`; NAMESPACE_OBJECT pattern recognizers to `pyan.recognizers`. Public API (`create_callgraph`, `create_modulegraph`, `main`) unchanged.
- **Test suite reorganised.** `test_features.py` split into per-concern files (`test_classes.py`, `test_functions.py`, `test_iteration.py`, `test_async_context.py`, `test_match.py`, `test_assignments.py`, `test_imports.py`, `test_type_params.py`, `test_misc.py`).
- **Flavor rename:** `Flavor.NAMESPACE` (synthetic structural marker for module/class/function scope bookkeeping) is now `Flavor.SCOPE`. The new `Flavor.NAMESPACE_OBJECT` represents a runtime namespace value (an `env` instance, a `SimpleNamespace` instance) — a `NAME` with a populated scope listing its statically-visible attributes. The Node represents the scope; the `Scope` class implements one — same concept at two layers.


---

## 2.5.0 (22 April 2026) — *Legend*

### New features

- **Wildcard imports now resolve to actual targets.** `from pkg import *` is desugared at analysis time against the target package's `__all__` when declared as a literal list/tuple of strings, and against the public-names rule (every module-scope name not starting with `_`) otherwise. Names reached via wildcard — including those re-exported through `__init__.py` — now appear as concrete edges in the call graph instead of as spurious `*.*` residue at the importer's module level. Non-literal `__all__` forms (augmented assignment, dynamic construction) fall back to the public-names rule with a debug log. (#126)

### Internal

- **Prescan phase added before the two visitor passes.** `CallGraphVisitor.process` now does a lightweight scope + `__all__` walk over every input file up front, so cross-module metadata is fully populated before pass 1. This makes wildcard desugaring order-independent — the consumer of a wildcard import no longer has to appear after the exporting package in the filename list.


---

## 2.4.3 (20 April 2026)

### Bug fixes

- **Names referenced inside a decorator's arguments are now attributed to the decorated function**, not only to the enclosing module. Previously, a function decorated with e.g. `@app.get("/x", dependencies=[Depends(Guard())])` showed no uses of `Depends` or `Guard` — those edges landed on the module instead. The function now also gets a uses edge to each target referenced in its decorator arguments, mirroring the existing treatment of default values. (#125 — thanks @doctorgu)
- **Class decorators are now analyzed** — previously `visit_ClassDef` ignored `decorator_list` entirely, so `@dataclass` or `@register(kind="x")` on a class produced no uses edges anywhere. Class decorators now behave like function decorators: the decorator expression is visited at module scope, and referenced names are also attributed to the decorated class.


---

## 2.4.2 (16 April 2026) — *Benchmark*

*No user-visible changes in this release; the Sphinx extension is now covered by an end-to-end test, so what was previously advertised is now verified.*

### Internal

- **Build system migrated from hatchling+uv to PDM** (`pdm-backend`). No user-visible changes; `pip install pyan3` works as before.
- **Sphinx extension: end-to-end integration test** covering `sphinx-build`, the `.. callgraph::` directive, pan/zoom HTML wiring, and directive option propagation. Uses an in-test `dot` stub, so CI needs no system Graphviz. Closes #114. (#124 — thanks @BlocksecPHD)


---

## 2.4.1 (11 April 2026) — *Hotfix: Terra Generica*

### Bug fixes

- **Crash on PEP 695 generic syntax** — `class C[T]`, `def f[T]`, and
  `type A[T] = ...` (Python 3.12+) caused a `KeyError` in
  `visit_FunctionDef` because CPython's `symtable` inserts an implicit
  type-parameter scope that doubled the namespace path.  The fix
  preserves the type-parameter scope as a proper lexical closure
  (essentially a let-over-lambda), matching Python's actual scoping
  semantics.  Handles all PEP 695 forms: generic classes, generic
  functions, generic methods, nested generics, multiple/bounded type
  parameters, and type parameter shadowing in class bodies.
  (#123 — thanks @uselessscat)

### Internal

- **Visitor scope management via context managers** — `visit_Module`,
  `visit_ClassDef`, `visit_FunctionDef`, and `visit_TypeAlias` now use
  `contextlib.contextmanager`-based helpers (`_module_scope`,
  `_class_scope`, `_function_scope`, `_type_params_scope`) instead of
  manual push/pop pairs, guaranteeing cleanup on exception.


---

## 2.4.0 (3 April 2026) — *Here be dragons*

### New features

- **Node tooltips in DOT output** — all defined nodes now carry a `tooltip`
  attribute containing the fully qualified name plus annotation details
  (filename, line number, flavor).  This is always emitted, independent of
  `--annotated`.  Graph viewers that support the `tooltip` attribute (such
  as [raven-xdot-viewer](https://github.com/Technologicat/raven)) can
  display this information on hover.

### Internal

- **`Node.get_annotation_parts()`** — new method that serves as the single
  source of truth for annotation content, used by both the label methods
  and the tooltip builder.


---

## 2.3.1 (2 April 2026) — *Hotfix*

### Bug fixes

- **Relative imports in `__init__.py` resolve to wrong parent package** —
  `from . import alpha` in a nested package init (e.g. `pkg/sub/__init__.py`)
  resolved to the grandparent (`pkg.alpha`) instead of the package itself
  (`pkg.sub.alpha`).  Affected all `__init__` modules whose fully qualified
  name contains at least one dot; top-level packages were correct by accident.
  The bug was present in both file-based and sans-IO (`from_sources`) modes.
  (#121 — thanks @tristanlatr for spotting this in the #101 follow-up)

### Notes

- **`from_sources()`: `__init__` naming convention** — to get correct relative
  import resolution for package `__init__` modules, pass `"pkg.sub.__init__"`
  as the module name (not just `"pkg.sub"`). The previous behaviour silently
  produced wrong or missing edges. Applies to both `CallGraphVisitor.from_sources()`
  and `ImportVisitor.from_sources()`.


---

## 2.3.0 (2 April 2026) — *Carta marina* edition

### New features

- **File exclusion** (`-x` / `--exclude`) — exclude files matching glob
  patterns before analysis.  Patterns without a path separator match
  against the basename (e.g. `test_*.py`); patterns with a separator
  match against the full path (e.g. `*/tests/*`).  Available in both
  call-graph and module-level modes, via CLI, Python API (`exclude`
  parameter in `create_callgraph` / `create_modulegraph`), and the
  Sphinx directive (`:exclude:` option, comma-separated).
  (#119 — thanks @lightswitch05)

- **Class-level constant attribute access** — accessing class constants
  (e.g. `Color.RED` on an Enum, or `Config.DEBUG`) now creates a uses
  edge to the class itself, so these classes no longer appear
  disconnected in the graph.  (#113)

- **Sans-IO analysis via `from_sources`** — `CallGraphVisitor.from_sources()`
  and `create_callgraph(sources=...)` accept `(source_text, module_name)`
  pairs (or `(ast.Module, module_name)`) for analysis without any file
  I/O.  Useful for embedding pyan in tools that already have source text
  in memory, or for analyzing ASTs from macro expanders.
  (#101 — thanks @tristanlatr)

- **Per-anonymous-scope isolation** — multiple lambdas or comprehensions
  in the same function no longer share a single scope.  Each instance
  now gets a numbered scope key (e.g. `listcomp.0`, `listcomp.1`),
  preventing the second instance's bindings from overwriting the first's.
  Works on both pre-3.12 (symtable-based) and 3.12+ (PEP 709 synthetic)
  scope paths.  (#110)

- **Module-graph multi-project coloring** — modules are now colored by
  top-level directory relative to the project root, matching the
  call-graph analyzer's approach. Previously, modules from different
  projects could share colors if their immediate parent directories
  had the same name.  (#111)

- **Class-prefixed method labels when ungrouped** — when grouping is off,
  method labels are now prefixed with the class name (e.g. `MyClass.run`
  instead of just `run`), making it possible to tell which class a method
  belongs to without annotations.  (#112)


---

## 2.2.2 (23 March 2026) — *Hotfix*

### Bug fixes

- **Namespace packages lose cross-module edges** — when a regular package
  (with `__init__.py`) called into a namespace package (without
  `__init__.py`), the edge was silently lost.  `get_module_name()` used
  `__init__.py` as the sole package marker, stripping namespace-package
  directories from module names and breaking edge resolution.  The analyzer
  now auto-infers the project root from the input filenames and uses it
  consistently for all module name resolution.  (#117 — thanks @doctorgu)

### Internal

- **`infer_root()` promoted to public API** — moved from `modvis._infer_root`
  to `anutils.infer_root`, shared by both the call-graph and module-graph
  analyzers.
- **`get_module_name()` `root=None` mode deprecated** — the heuristic
  walk-up is unreliable for namespace packages.  All internal call sites
  now always pass an explicit root.
- **Root excluded from module names** — `get_module_name()` with an explicit
  root no longer includes the root directory's basename in the output,
  matching Python's `sys.path` semantics.


---

## 2.2.1 (22 March 2026) — *Hotfix*

### Documentation

- **Recommended options in README** — added a section with recommended CLI
  options for common use cases: clean uses-only graphs, `fdp` layout for
  larger projects, and `--depth 1` for high-level overviews.  Re-rendered
  the example graph with `--no-defines --concentrate`.
- **`--concentrate` precision caveat** — noted that GraphViz's edge
  concentration can produce small gaps at split/merge points.

### Bug fixes

- **Missing uses edges for names in default argument values** — the #61 fix
  (2.2.0) correctly moved default-value visiting to the enclosing scope, but
  lost uses edges from the function to names referenced in its defaults.
  `def f(cb=wrapper(func))` now correctly shows `f → wrapper` and
  `f → func`.  (#116)
- **`--depth` dropped almost all uses edges** — `filter_by_depth` counted
  raw dots in the fully qualified name, so modules with dotted names (e.g.
  `pkg.sub.mod`) inflated the depth of every node inside them.  Ancestor
  lookup then created phantom nodes with the wrong namespace/name split,
  which were silently discarded.  Depth is now computed relative to each
  node's containing module, giving consistent behaviour regardless of
  package depth.  The depth scale is: 0 = modules, 1 = classes/top-level
  functions, 2 = methods, etc.


---

## 2.2.0 (16 March 2026) — *Terra cognita* edition

### Bug fixes

- **Deterministic edge ordering** — all output writers now sort edges by
  `(source, target)`, making output reproducible across runs.  Previously
  the order depended on dict iteration order and could change between calls.
  (#77, PR #78 — thanks @aurelg)
- **DOT identifier quoting** — node IDs and subgraph names in DOT output are
  now double-quoted, so directory names containing dashes (e.g. `my-project`)
  no longer produce invalid DOT files.  (#71)
- **BrokenPipeError on piped output** — `pyan3` now resets SIGPIPE to the
  default handler, so piping to commands like `head` exits cleanly instead
  of printing a traceback.  (#75)
- **Crash on lambda or comprehension as default argument** — default value
  expressions are now visited in the enclosing scope (matching Python's
  evaluation semantics), fixing `ValueError: Unknown scope '...lambda'`
  and similar crashes.  (#61)
- **Spurious cross-module edges from wildcard expansion** — `expand_unknowns()`
  now checks import relationships before expanding `*.name` wildcards,
  preventing false edges between modules that don't import each other.
  Import tracking is per-namespace, so function-level imports are scoped
  correctly — a function-level import does not leak to sibling functions.
  Postprocessing order changed to resolve→contract→expand.  (#88)
- **`get_module_name` mangled paths with `.py` in directory names** — e.g.
  `wheel-0.37.1-py2.py3-none-any/...`.  Now uses `removesuffix(".py")`
  instead of `replace(".py", "")`.  (PR #97 — thanks @CannedFish)
- **`resolve_imports` KeyError** — `self.defines_edges[to_node]` could raise
  `KeyError` for imported items with no defines edges.  Now uses `.get()`
  with a default.  (PR #95, PR #97 — thanks @anetczuk, @CannedFish)

### New features

- **`--dot-ranksep`** — control rank separation in GraphViz output
  (inches).  (PR #74 — thanks @maciejczyzewski)
- **`--graphviz-layout`** — select layout algorithm (`dot`, `fdp`, `neato`,
  `sfdp`, `twopi`, `circo`).  Available in both call-graph and
  module-level modes, and from the Python APIs.  (PR #74 — thanks
  @maciejczyzewski)
- **`--direction`** — control graph filter traversal: ``down`` (callees
  only), ``up`` (callers only), or ``both`` (default).  Requires
  ``--function`` or ``--namespace``.  Also available as a ``direction``
  parameter in the ``create_callgraph()`` API.  (PR #95 — thanks
  @anetczuk for the original idea)
- **`__init__` modules omitted by default in modvis** — reduces clutter
  in module dependency graphs.  Use ``--init`` (CLI) or
  ``with_init=True`` (API) to include them.  (#20)
- **Directory input** — passing a directory path as a positional argument
  now auto-globs ``**/*.py``.  Works in both call-graph and module-level
  modes, CLI and API.  (#66)
- **`--concentrate`** — merge bidirectional edges into single
  double-headed arrows (GraphViz ``concentrate`` attribute).  Available
  in both call-graph and module-level modes, CLI and API.  (#21)
- **`--paths-from` / `--paths-to`** — list call paths between two
  functions.  Output is one path per line, sorted shortest first
  (among those found; DFS discovery order, capped by ``--max-paths``,
  default 100).  (#12)
- **`--depth`** — collapse the call graph to a maximum nesting level.
  ``0`` = modules only, ``1`` = + classes/top-level functions,
  ``2`` = + methods, ``max`` = full detail (default).  Edges to deeper
  nodes are redirected to their ancestor; self-edges suppressed.  (#80)

### Housekeeping

- CI linter migrated from flake8 to ruff.
- Converted %-formatting and `.format()` to f-strings throughout.
- Resolved all ruff lint warnings.


## 2.1.0 (2026-03-10)

### New features

- Plain-text output format (`--text` / `format="text"`) for both call-graph
  and module-level modes.  Sorted adjacency list with `[D]`/`[U]` edge tags.
- **`del` statement protocol tracking** — `del obj.attr` now generates a uses
  edge to `__delattr__`, and `del obj[key]` to `__delitem__`.  Complements the
  existing `__enter__`/`__exit__` tracking for `with`.
- **Iterator protocol tracking** — `for` loops, `async for` loops, and
  comprehensions now generate uses edges to `__iter__`/`__next__` (or
  `__aiter__`/`__anext__` for async).  Comprehension generators respect
  the `is_async` flag.
- **Local variable noise suppression** — `visit_Name` no longer creates
  wildcard `UNKNOWN`-flavored nodes for local variables with no resolved value.
  Eliminates spurious edges for loop counters, temporaries, and other locals
  that don't contribute to the call graph.
- **Positional matching for starred tuple unpacking** — `a, b, *c = x, y, z, w`
  now binds `a→x`, `b→y`, `*c→{z, w}` instead of the previous Cartesian
  product (every target bound to every value).  Works for a single star at any position
  on the LHS.  Cartesian fallback remains for cases that can't be resolved
  statically.
- `--version` CLI flag.

### Bug fixes

- Fix `--defines` being off by default due to an argparse quirk —
  `store_true` implicitly sets `default=False`, which won the shared
  dest over `--no-defines`' explicit `default=True`.  Defines edges
  (dashed gray arrows) now appear by default as documented.

### Documentation

- Reorganized README with table of contents.
- Python API example for call-graph mode.
- Updated Features section with all v2.0+ additions.
- Consolidated inline TODO items into `TODO_DEFERRED.md`.
- New synthetic showcase graph (orbital mechanics theme) demonstrating
  uses edges, self-recursion, mutual recursion, HSL coloring, and
  namespace grouping.

### Housekeeping

- Bumped `actions/checkout` to v6, `actions/setup-python` to v6.


## 2.0.0 (2026-02-19)

**Python 3.10–3.14.** This release drops support for Python < 3.10.

### New features

- **Module-level import dependency analysis** — `--module-level` CLI flag and
  `create_modulegraph()` Python API.
  - Visualizes which modules import which, with import cycle detection (`-C`/`--cycles`).
  - This replaces the previous separate `modvis.py` that used to live at the project root.
  - This analyzer now supports `--root` — explicit project root directory; inferred by default
    (walks up past `__init__.py` directories).

- **Supports all new syntax added after Python 3.6, up to and including 3.14.**
  - `type` statement (PEP 695 type aliases, including parameterized aliases)
    and inlined comprehension scopes.
  - Walrus operator (expression assignment, `:=`) — tracked as both a use
    (RHS) and a definition.
  - **`async with`** — `__aenter__`/`__aexit__` protocol edges.
  - **`match` statement** — class patterns, guard expressions, and body calls.
  - **Type annotations** — `AnnAssign`, function argument/return annotations,
    and class-body annotations generate "uses" edges.

- **All five output formats** (`dot`, `svg`, `html`, `tgf`, `yed`) available
  from both `create_callgraph()` and `create_modulegraph()` APIs.

### Internal/maintainability improvements

- Modernized build system (hatchling via `pyproject.toml`).
- Eliminated internal `self.last_value` state — analysis uses return values
  and `_bind_target()` throughout.
- Deduplicated `create_callgraph()` / `main()` analysis pipeline via shared
  `_build_graph()`.
- `resolve()` (modvis) now uses keyword-only parameters.
- `sanitize_exprs` renamed to `canonize_exprs` (the function canonicalizes,
  it does not sanitize).
- Comprehensive test suite: 94 tests (90 on 3.10, 94 on 3.12+), 73% coverage.
- CI: GitHub Actions matrix (3.10–3.14), flake8 lint, Codecov integration.
- Zero flake8 warnings across the codebase.
- Sphinx extension verified and smoke-tested with current Sphinx.

### Bug fixes

- Fix CLI crash on relative paths (contributed by Joenio Marques da Costa).
- Fix `CallGraphVisitor` positional arguments issue (contributed by kuuurt).
- Fix modvis `from`-import to detect submodule dependencies.
- Fix modvis `filename_to_module_name` cwd fragility — paths are now made
  relative to an inferred (or explicit) project root.

### Contributors

Thanks to kuuurt, Joenio Marques da Costa (analizo), and A M (BackBenchDevs)
for contributions included in this release.

Thanks also to Anthropic for Claude Opus 4.6 and Claude Code.


## 1.2.0 (2021-02-11)

Last 1.x release.

The last compatible language version was Python 3.6.

See the git history for details.

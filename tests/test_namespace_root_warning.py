"""Import evidence should expose an ambiguous inferred namespace-package root."""

import logging
from pathlib import Path
import subprocess
import sys

import pytest

from pyan.analyzer import CallGraphVisitor
from pyan.modvis import ImportVisitor

VISITORS = [CallGraphVisitor, ImportVisitor]


def _sources(tmp_path, statement):
    package = tmp_path / "nspkg"
    package.mkdir()
    leaf = package / "leaf.py"
    user = package / "user.py"
    leaf.write_text("LEAF = 1\n", encoding="utf-8")
    user.write_text(statement + "\ndef go():\n    return 1\n", encoding="utf-8")
    return package, [str(leaf), str(user)]


def _advisories(caplog):
    return [record.message for record in caplog.records if "--root" in record.message]


@pytest.mark.parametrize("visitor", VISITORS)
@pytest.mark.parametrize("statement", [
    "import nspkg.leaf",
    "import nspkg.leaf as local",
    "from nspkg.leaf import LEAF",
    "from nspkg import leaf",
])
def test_absolute_import_exposes_inferred_namespace_root(tmp_path, caplog, visitor, statement):
    package, files = _sources(tmp_path, statement)
    with caplog.at_level(logging.WARNING):
        result = visitor(files, logger=logging.getLogger("pyan-test"))
    advisories = _advisories(caplog)
    assert len(advisories) == 1
    assert "namespace package" in advisories[0] and "nspkg" in advisories[0]
    assert result.root == str(package)  # Advisory only: never silently reroot.
    names = result.modules if isinstance(result, ImportVisitor) else result.module_to_filename
    assert set(names) == {"leaf", "user"}


@pytest.mark.parametrize("visitor", VISITORS)
def test_explicit_root_is_quiet_and_retains_package_names(tmp_path, caplog, visitor):
    _package, files = _sources(tmp_path, "from nspkg.leaf import LEAF")
    result = visitor(files, root=str(tmp_path), logger=logging.getLogger("pyan-test"))
    assert not _advisories(caplog)
    names = result.modules if isinstance(result, ImportVisitor) else result.module_to_filename
    assert set(names) == {"nspkg.leaf", "nspkg.user"}


@pytest.mark.parametrize("visitor", VISITORS)
@pytest.mark.parametrize("marker", ["pyproject.toml", "setup.py", "setup.cfg"])
def test_project_root_marker_is_quiet(tmp_path, caplog, visitor, marker):
    package, files = _sources(tmp_path, "import nspkg.leaf")
    (package / marker).write_text("", encoding="utf-8")
    visitor(files, logger=logging.getLogger("pyan-test"))
    assert not _advisories(caplog)


@pytest.mark.parametrize("visitor", VISITORS)
@pytest.mark.parametrize("statement", ["import nspkg_extra", "from .nspkg import leaf", "import os"])
def test_unrelated_or_relative_imports_are_quiet(tmp_path, caplog, visitor, statement):
    _package, files = _sources(tmp_path, statement)
    visitor(files, logger=logging.getLogger("pyan-test"))
    assert not _advisories(caplog)


@pytest.mark.parametrize("visitor", VISITORS)
def test_multiple_imports_produce_one_advisory(tmp_path, caplog, visitor):
    _package, files = _sources(tmp_path, "import nspkg.leaf\nfrom nspkg import leaf")
    visitor(files, logger=logging.getLogger("pyan-test"))
    assert len(_advisories(caplog)) == 1


@pytest.mark.parametrize("visitor", VISITORS)
def test_structural_advisory_is_not_duplicated(tmp_path, caplog, visitor):
    package, files = _sources(tmp_path, "import nspkg.leaf")
    subpackage = package / "sub"
    subpackage.mkdir()
    (subpackage / "__init__.py").write_text("", encoding="utf-8")
    moved = []
    for file in files:
        source = Path(file)
        target = subpackage / source.name
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        moved.append(str(target))
    visitor(moved, logger=logging.getLogger("pyan-test"))
    assert len(_advisories(caplog)) == 1


@pytest.mark.parametrize("visitor", VISITORS)
def test_in_memory_names_need_no_root_advisory(caplog, visitor):
    visitor.from_sources([("from nspkg.leaf import LEAF", "nspkg.user"), ("LEAF = 1", "nspkg.leaf")])
    assert not _advisories(caplog)


@pytest.mark.parametrize("visitor", VISITORS)
def test_skipped_file_does_not_change_the_root_advisory(tmp_path, caplog, visitor):
    package = tmp_path / "nspkg"
    subpackage = package / "sub"
    subpackage.mkdir(parents=True)
    bad = package / "bad.py"
    leaf = subpackage / "leaf.py"
    user = subpackage / "user.py"
    bad.write_text("def broken(\n", encoding="utf-8")
    leaf.write_text("LEAF = 1\n", encoding="utf-8")
    user.write_text("from nspkg.sub.leaf import LEAF\n", encoding="utf-8")
    result = visitor([str(bad), str(leaf), str(user)], logger=logging.getLogger("pyan-test"))
    assert result.root == str(package)
    assert len(_advisories(caplog)) == 1


def test_module_cli_reports_explicit_root_remedy(tmp_path):
    _package, files = _sources(tmp_path, "from nspkg.leaf import LEAF")
    command = [sys.executable, "-m", "pyan", "--module-level", *files, "--text"]
    inferred = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "--root" in inferred.stderr and "namespace package" in inferred.stderr
    explicit = subprocess.run([*command, "--root", str(tmp_path)], capture_output=True, text=True, check=True)
    assert "--root" not in explicit.stderr
    assert explicit.stdout == "nspkg.user\n    [U] nspkg.leaf\n"

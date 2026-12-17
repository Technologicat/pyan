"""Invariants for the documentation itself.

Every tracked Markdown document's links resolve — anchors, tables of contents, links to files — and the
README's table of contents lists every heading, in order. Checked by `spiritlevel`, whose settings are in
`[tool.spiritlevel.links]` in `pyproject.toml`; its own test suite covers the checker against documents
broken on purpose.
"""

import pathlib
import subprocess

import pytest
from spiritlevel.config import load_settings
from spiritlevel.links import check_repo

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _in_git_work_tree():
    result = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"],
                            capture_output=True, text=True)
    return result.returncode == 0 and result.stdout.strip() == "true"


@pytest.mark.skipif(not _in_git_work_tree(), reason="the documents to check are the ones git tracks")
def test_docs_links_and_tables_of_contents_resolve():
    settings = load_settings(ROOT, "links")
    complete_toc = settings.get("complete-toc", ())
    assert "README.md" in complete_toc, "the README's table of contents is meant to list every heading"
    results, n_checked = check_repo(ROOT, complete_toc=complete_toc, exclude=settings.get("exclude", ()))
    assert n_checked > 0, "no tracked Markdown found, so this test checked nothing"
    assert results == {}, results

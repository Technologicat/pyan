"""Invariants for the documentation itself.

Every tracked Markdown document's links resolve — anchors, tables of contents, links to files — and the
README's table of contents lists every heading, in order. Checked by `spiritlevel`, whose settings are in
`[tool.spiritlevel.links]` in `pyproject.toml`; its own test suite covers the checker against documents
broken on purpose.
"""

import pathlib

import pytest
from spiritlevel.config import load_settings
from spiritlevel.links import NotInGitWorkTree, check_project

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_docs_links_and_tables_of_contents_resolve():
    complete_toc = load_settings(ROOT, "links").get("complete-toc", ())
    assert "README.md" in complete_toc, "the README's table of contents is meant to list every heading"
    try:
        results, n_checked = check_project(ROOT)
    except NotInGitWorkTree:
        pytest.skip("the documents to check are the ones git tracks")
    assert n_checked > 0, "no tracked Markdown found, so this test checked nothing"
    assert results == {}, results

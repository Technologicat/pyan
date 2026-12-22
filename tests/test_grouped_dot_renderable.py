"""The grouped DOT output must be something graphviz can actually lay out (#146).

``pyan3 --dot --grouped`` writes one cluster per module and draws edges between
nodes that live in different clusters. Graphviz rejects some of those drawings
with ``trouble in init_rank`` and exits non-zero, so a user who pipes the output
into ``dot`` gets no diagram at all. This test renders the package's own sources
through graphviz, which is the smallest input that still reproduces it.
"""

import glob
import os
import shutil
import subprocess
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYAN_SOURCES = sorted(glob.glob(os.path.join(REPO_ROOT, "pyan", "*.py")))


@pytest.mark.xfail(
    strict=True,
    reason="gh-146: graphviz reports 'trouble in init_rank' for the grouped drawing",
)
@pytest.mark.skipif(shutil.which("dot") is None, reason="graphviz's dot is not installed")
def test_grouped_dot_of_the_package_is_renderable(tmp_path):
    dot_path = tmp_path / "graph.dot"
    generated = subprocess.run(
        [sys.executable, "-m", "pyan", "--dot", "--grouped", "--file", str(dot_path), *PYAN_SOURCES],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert generated.returncode == 0, generated.stderr[-2000:]

    rendered = subprocess.run(
        ["dot", "-Tcanon", str(dot_path), "-o", os.devnull],
        capture_output=True,
        text=True,
    )
    assert rendered.returncode == 0, rendered.stderr[:2000]

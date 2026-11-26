"""The golden-image fixture in conftest.py, run in a throwaway pytest project."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

TESTS = Path(__file__).resolve().parent

PROBE = """
from PIL import Image

def test_probe(golden):
    image = Image.new("RGB", {size})
    image.putpixel((3, 2), {color})
    golden(image, "probe")
"""


@pytest.fixture
def project(tmp_path):
    """A copy of conftest.py with one golden test, away from the real goldens."""
    root = tmp_path / "project"
    root.mkdir()
    shutil.copy(TESTS / "conftest.py", root)
    (root / "pytest.ini").write_text("[pytest]\n")

    def run(color, *options, size=(32, 16)):
        probe = PROBE.format(color=color, size=size)
        (root / "test_probe.py").write_text(probe)
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--basetemp={tmp_path / 'out dir'}",  # artifact paths with a space
                *options,
            ],
            cwd=root,
            env={**os.environ, "PYTHONPATH": str(TESTS.parent)},
            capture_output=True,
            text=True,
            check=False,
        )

    run.golden = root / "golden" / "probe.png"
    run.root = root
    return run


def read(path):
    with Image.open(path) as image:
        return image.convert("RGB")


def named_path(output, label):
    return Path(re.search(rf"^{label}: (.+\.png)$", output, re.MULTILINE)[1])


def test_missing_golden_fails_and_is_not_written(project):
    result = project((255, 0, 0))
    assert result.returncode == 1, result.stdout
    assert "missing golden" in result.stdout
    assert not project.golden.exists()
    actual = named_path(result.stdout, "actual")
    assert read(actual).getpixel((3, 2)) == (255, 0, 0)
    assert not actual.is_relative_to(project.root)


def test_update_golden_writes_the_file_and_then_it_passes(project):
    result = project((255, 0, 0), "--update-golden")
    assert result.returncode == 0, result.stdout
    assert read(project.golden).getpixel((3, 2)) == (255, 0, 0)
    assert project((255, 0, 0)).returncode == 0


def test_update_golden_rewrites_a_stale_golden(project):
    project((255, 0, 0), "--update-golden")
    assert project((0, 255, 0), "--update-golden").returncode == 0
    assert read(project.golden).getpixel((3, 2)) == (0, 255, 0)


def test_mismatch_fails_and_writes_actual_and_diff(project):
    project((255, 0, 0), "--update-golden")
    result = project((254, 0, 0))
    assert result.returncode == 1, result.stdout
    assert "differs from golden" in result.stdout
    assert read(project.golden).getpixel((3, 2)) == (255, 0, 0)
    actual = named_path(result.stdout, "actual")
    diff = named_path(result.stdout, "diff")
    assert read(actual).getpixel((3, 2)) == (254, 0, 0)
    marked = read(diff)
    assert marked.size == (32, 16)
    assert marked.getbbox() == (3, 2, 4, 3)
    for path in (actual, diff):
        assert not path.is_relative_to(project.root)


@pytest.mark.parametrize(("stored", "actual"), [(32, 33), (33, 32)])
def test_size_only_mismatch_marks_the_extra_column(project, stored, actual):
    project((255, 0, 0), "--update-golden", size=(stored, 16))
    result = project((255, 0, 0), size=(actual, 16))
    assert result.returncode == 1, result.stdout
    marked = read(named_path(result.stdout, "diff"))
    assert marked.size == (33, 16)
    assert marked.getbbox() == (32, 0, 33, 16)

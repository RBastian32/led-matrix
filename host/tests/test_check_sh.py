"""The board check in ../../check.sh, run on a copy with stub make and cmake."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK_SH = Path(__file__).parents[2] / "check.sh"

# Configure writes the cache of a build dir set up for $STUB_BOARD, and build
# writes the UF2. The cache names no compiler, so check.sh stops after step 2.
STUB_CMAKE = """#!/bin/sh
if [ "$1" = --build ]; then
    echo uf2 > "$2/matrix_fw.uf2"
else
    mkdir -p firmware/build
    echo "PICO_BOARD:STRING=$STUB_BOARD" > firmware/build/CMakeCache.txt
fi
"""


def run_check(tmp_path, cached_board, env_board=None):
    shutil.copy(CHECK_SH, tmp_path / "check.sh")
    build = tmp_path / "firmware" / "build"
    build.mkdir(parents=True)
    (build / "matrix_fw.uf2").write_text("stale")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, script in [("make", "#!/bin/sh\n"), ("cmake", STUB_CMAKE)]:
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key != "PICO_BOARD"}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["STUB_BOARD"] = cached_board
    if env_board is not None:
        env["PICO_BOARD"] = env_board
    result = subprocess.run(
        ["bash", str(tmp_path / "check.sh")],
        check=False,
        env=env,
        capture_output=True,
        text=True,
    )
    return result, build


@pytest.mark.parametrize(
    ("cached_board", "env_board", "expected_board"),
    [("pico2", None, "school_rp2350b"), ("school_rp2350b", "pico2", "pico2")],
)
def test_wrong_board_fails_and_leaves_no_uf2(
    tmp_path, cached_board, env_board, expected_board
):
    result, build = run_check(tmp_path, cached_board, env_board)

    assert result.returncode != 0
    assert (
        f"configured for PICO_BOARD={cached_board}, expected {expected_board}:"
        " delete firmware/build" in result.stderr
    )
    assert not (build / "matrix_fw.uf2").exists()
    assert (build / "CMakeCache.txt").exists()


@pytest.mark.parametrize(
    ("cached_board", "env_board"),
    [("school_rp2350b", None), ("pico2", "pico2")],
)
def test_expected_board_is_built(tmp_path, cached_board, env_board):
    result, build = run_check(tmp_path, cached_board, env_board)

    assert (build / "matrix_fw.uf2").read_text() == "uf2\n"
    assert "delete firmware/build" not in result.stderr

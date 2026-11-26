"""The board check in ../../check.sh, run on a copy with stub make and cmake."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK_SH = Path(__file__).parents[2] / "check.sh"

# Like cmake, configure takes the board from -DPICO_BOARD, else from the existing
# cache, else from the default in CMakeLists.txt. Build writes the UF2. The cache
# names no compiler, so check.sh stops after step 2.
STUB_CMAKE = """#!/bin/sh
if [ "$1" = --build ]; then
    echo uf2 > "$2/matrix_fw.uf2"
    exit
fi
cache=firmware/build/CMakeCache.txt
board=$(sed -n 's/^PICO_BOARD:STRING=//p' "$cache" 2>/dev/null)
for arg in "$@"; do
    case $arg in -DPICO_BOARD=*) board=${arg#*=} ;; esac
done
mkdir -p firmware/build
echo "PICO_BOARD:STRING=${board:-school_rp2350b}" > "$cache"
"""


def run_check(tmp_path, cached_board=None, env_board=None):
    shutil.copy(CHECK_SH, tmp_path / "check.sh")
    build = tmp_path / "firmware" / "build"
    build.mkdir(parents=True)
    (build / "matrix_fw.uf2").write_text("stale")
    if cached_board is not None:
        (build / "CMakeCache.txt").write_text(f"PICO_BOARD:STRING={cached_board}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, script in [("make", "#!/bin/sh\n"), ("cmake", STUB_CMAKE)]:
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key != "PICO_BOARD"}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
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


@pytest.mark.parametrize(
    ("env_board", "expected_board"),
    [(None, "school_rp2350b"), ("pico2", "pico2")],
)
def test_fresh_build_dir_is_configured_for_expected_board(
    tmp_path, env_board, expected_board
):
    result, build = run_check(tmp_path, env_board=env_board)

    assert (build / "CMakeCache.txt").read_text() == (
        f"PICO_BOARD:STRING={expected_board}\n"
    )
    assert (build / "matrix_fw.uf2").read_text() == "uf2\n"
    assert "delete firmware/build" not in result.stderr

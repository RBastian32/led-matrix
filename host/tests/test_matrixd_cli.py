import pytest

from matrixd.__main__ import main

SUBCOMMANDS = ["run", "sim", "send-test", "list-ports"]


def test_help_lists_all_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for name in SUBCOMMANDS:
        assert name in out


@pytest.mark.parametrize(
    "argv",
    [
        ["run"],
        ["run", "--config", "x.toml"],
        ["sim"],
        ["sim", "--scale", "4", "--out", "frames"],
        ["send-test", "bars"],
        ["list-ports"],
    ],
)
def test_subcommand_is_not_implemented_yet(argv, capsys):
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert "not implemented yet" in captured.err
    assert captured.out == ""


def test_sim_scale_defaults_to_12():
    from matrixd.__main__ import build_parser

    args = build_parser().parse_args(["sim"])
    assert args.scale == 12
    assert args.out is None


def test_send_test_requires_pattern():
    with pytest.raises(SystemExit) as exc:
        main(["send-test"])
    assert exc.value.code == 2


def test_no_subcommand_is_an_error():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2

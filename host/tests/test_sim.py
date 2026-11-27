"""matrixd sim: PNG output, and the window with a fake Tk."""

import sys
from pathlib import Path
from types import ModuleType

import PIL
import pytest
from matrixd.__main__ import main
from matrixd.showcase import Showcase
from PIL import Image


def enlarged(elapsed, scale, width=32, height=16):
    frame = Showcase(width, height).draw(elapsed)
    return frame.resize((width * scale, height * scale), Image.Resampling.NEAREST)


class TclError(Exception):
    pass


class FakeTk:
    """Runs the after() callbacks on the fake clock; closes after `frames`."""

    def __init__(self, clock, frames):
        self.clock = clock
        self.frames = frames
        self.shown = []
        self.pending = []
        self.on_close = None
        self.destroyed = False

    def title(self, text):
        pass

    def resizable(self, width, height):
        pass

    def protocol(self, name, func):
        assert name == "WM_DELETE_WINDOW"
        self.on_close = func

    def after(self, ms, func):
        self.pending.append((ms, func))

    def mainloop(self):
        while not self.destroyed:
            ms, func = self.pending.pop(0)
            self.clock.sleep(ms / 1000)
            if self.frames is not None and len(self.shown) >= self.frames:
                self.on_close()
            else:
                func()

    def destroy(self):
        assert not self.destroyed
        self.destroyed = True


class FakeLabel:
    def __init__(self, root, **options):
        self.root = root

    def pack(self):
        pass

    def configure(self, image):
        self.root.shown.append(image.image)


class FakePhotoImage:
    def __init__(self, image, master):
        self.image = image


@pytest.fixture
def fake_tk(monkeypatch, clock):
    """Installs a fake tkinter and ImageTk; set .frames to close the window."""
    tk = ModuleType("tkinter")
    tk.TclError = TclError
    tk.frames = None
    tk.roots = []

    def make_root():
        tk.roots.append(FakeTk(clock, tk.frames))
        return tk.roots[-1]

    tk.Tk = make_root
    tk.Label = FakeLabel
    image_tk = ModuleType("PIL.ImageTk")
    image_tk.PhotoImage = FakePhotoImage
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setitem(sys.modules, "PIL.ImageTk", image_tk)
    monkeypatch.setattr(PIL, "ImageTk", image_tk, raising=False)
    return tk


def test_out_writes_a_numbered_png_sequence(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tkinter", None)  # no window is needed
    out = tmp_path / "new" / "frames"
    assert main(["sim", "--out", str(out), "--seconds", "2", "--fps", "5"]) == 0
    names = sorted(p.name for p in out.iterdir())
    assert names == [f"frame_{n:05d}.png" for n in range(10)]
    for n, name in enumerate(names):
        with Image.open(out / name) as image:
            assert image.size == (32 * 12, 16 * 12)
            assert image.tobytes() == enlarged(n / 5, 12).tobytes()


def test_out_uses_the_scale_and_the_config_size(tmp_path):
    config = tmp_path / "c.toml"
    config.write_text("[panel]\nwidth = 8\nheight = 4\n")
    out = tmp_path / "frames"
    argv = ["sim", "--out", str(out), "--scale", "3", "--seconds", "0.1"]
    assert main([*argv, "--config", str(config)]) == 0
    [path] = out.iterdir()
    with Image.open(path) as image:
        assert image.size == (24, 12)


def test_out_defaults_to_one_full_cycle_at_10_fps(tmp_path):
    out = tmp_path / "frames"
    assert main(["sim", "--out", str(out), "--scale", "1"]) == 0
    assert len(list(out.iterdir())) == Showcase(32, 16).cycle_seconds * 10


def test_out_that_cannot_be_written_is_an_error(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert main(["sim", "--out", str(blocker)]) == 2
    assert str(blocker) in capsys.readouterr().err


def test_no_tk_suggests_out(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "tkinter", None)
    assert main(["sim"]) == 1
    assert "--out" in capsys.readouterr().err


def test_no_display_suggests_out(fake_tk, capsys):
    def no_display():
        raise TclError("no display name")

    fake_tk.Tk = no_display
    assert main(["sim"]) == 1
    err = capsys.readouterr().err
    assert "no display name" in err and "--out" in err


def test_closing_the_window_exits_cleanly(fake_tk, clock, capsys):
    fake_tk.frames = 3
    assert main(["sim", "--scale", "2"], clock=clock) == 0
    [root] = fake_tk.roots
    assert root.destroyed
    assert [image.size for image in root.shown] == [(64, 32)] * 3
    assert root.shown[0].tobytes() == enlarged(0, 2).tobytes()
    assert capsys.readouterr().err == ""


def test_seconds_closes_the_window(fake_tk, clock):
    start = clock()
    argv = ["sim", "--seconds", "1", "--fps", "4"]
    assert main(argv, clock=clock) == 0
    [root] = fake_tk.roots
    assert root.destroyed
    assert len(root.shown) == 4
    assert clock() - start == pytest.approx(1, abs=0.01)


@pytest.mark.parametrize(
    "option",
    [["--scale", "0"], ["--fps", "0"], ["--seconds", "0"], ["--seconds", "nan"]],
)
def test_out_of_range_options_are_rejected(option):
    with pytest.raises(SystemExit) as exc:
        main(["sim", *option])
    assert exc.value.code == 2


def test_a_reused_directory_holds_only_the_latest_export(tmp_path):
    out = tmp_path / "frames"
    argv = ["sim", "--out", str(out), "--scale", "1", "--fps", "5"]
    assert main([*argv, "--seconds", "2"]) == 0
    others = ["frame_99999.txt", "frame_final.png", "notes.png"]
    for name in others:
        (out / name).write_text("keep")
    assert main([*argv, "--seconds", "0.8"]) == 0
    frames = [f"frame_{n:05d}.png" for n in range(4)]
    assert sorted(p.name for p in out.iterdir()) == sorted(frames + others)


def test_render_time_does_not_lower_the_frame_rate(fake_tk, clock, monkeypatch):
    draw = Showcase.draw
    start = clock()
    times = []

    def slow_draw(showcase, elapsed):
        times.append(elapsed)
        clock.sleep(0.1)
        return draw(showcase, elapsed)

    monkeypatch.setattr(Showcase, "draw", slow_draw)
    argv = ["sim", "--seconds", "1", "--fps", "4"]
    assert main(argv, clock=clock) == 0
    assert times == pytest.approx([0, 0.25, 0.5, 0.75], abs=0.002)
    assert clock() - start == pytest.approx(1, abs=0.01)


@pytest.mark.parametrize(
    "name",
    ["frame_00000.png", "frame_00099.png", "FRAME_00001.PNG"],
)
@pytest.mark.parametrize("is_image", [True, False])
def test_a_frame_file_sim_did_not_write_stops_the_export(
    tmp_path, capsys, name, is_image
):
    out = tmp_path / "frames"
    out.mkdir()
    foreign = out / name
    if is_image:
        Image.new("RGB", (2, 2)).save(foreign)
    else:
        foreign.write_text("keep")
    before = foreign.read_bytes()
    argv = ["sim", "--out", str(out), "--scale", "1", "--seconds", "1"]
    assert main(argv) == 2
    assert [p.name for p in out.iterdir()] == [name]
    assert foreign.read_bytes() == before
    err = capsys.readouterr().err
    assert name in err and "not written by matrixd sim" in err


def test_a_refused_export_keeps_the_earlier_frames(tmp_path):
    out = tmp_path / "frames"
    argv = ["sim", "--out", str(out), "--scale", "1", "--fps", "5"]
    assert main([*argv, "--seconds", "2"]) == 0
    (out / "frame_00050.png").write_text("keep")
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    assert main([*argv, "--seconds", "0.8"]) == 2
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before


@pytest.mark.parametrize("scale", ["419", "100000000", "1" + "0" * 30])
@pytest.mark.parametrize("to_png", [True, False])
def test_an_unsupported_scale_is_a_usage_error(
    tmp_path, capsys, fake_tk, scale, to_png
):
    out = tmp_path / "frames"
    argv = ["sim", "--scale", scale, "--seconds", "1"]
    if to_png:
        argv += ["--out", str(out)]
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    assert "largest scale for this panel is 418" in capsys.readouterr().err
    assert not out.exists()
    assert fake_tk.roots == []


def test_the_largest_scale_is_accepted(fake_tk, clock):
    fake_tk.frames = 1
    assert main(["sim", "--scale", "418"], clock=clock) == 0
    [root] = fake_tk.roots
    assert [image.size for image in root.shown] == [(32 * 418, 16 * 418)]


@pytest.mark.parametrize("link", [Path.symlink_to, Path.hardlink_to])
@pytest.mark.parametrize("name", ["frame_00000.png", "frame_00099.png"])
def test_a_link_to_a_marked_frame_stops_the_export(tmp_path, capsys, link, name):
    argv = ["sim", "--scale", "1", "--seconds", "1", "--out"]
    assert main([*argv, str(tmp_path / "other")]) == 0
    external = tmp_path / "other" / "frame_00005.png"
    before = external.read_bytes()
    out = tmp_path / "frames"
    out.mkdir()
    link(out / name, external)
    capsys.readouterr()
    assert main([*argv, str(out)]) == 2
    assert [p.name for p in out.iterdir()] == [name]
    assert (out / name).samefile(external)
    assert external.read_bytes() == before
    assert name in capsys.readouterr().err


@pytest.mark.parametrize("name", ["FRAME_00000.PNG", "frame_000000.png"])
def test_another_spelling_of_a_frame_is_not_kept(tmp_path, name):
    out = tmp_path / "frames"
    argv = ["sim", "--out", str(out), "--scale", "1", "--fps", "5"]
    assert main([*argv, "--seconds", "0.8"]) == 0
    (out / "frame_00000.png").rename(out / name)
    assert main([*argv, "--seconds", "0.8"]) == 0
    assert sorted(p.name for p in out.iterdir()) == [
        f"frame_{n:05d}.png" for n in range(4)
    ]


@pytest.mark.parametrize("fails_on", [1, 3])
def test_a_display_failure_closes_the_window(
    fake_tk, clock, monkeypatch, capsys, fails_on
):
    shown = []

    def photo(image, master):
        shown.append(image)
        if len(shown) == fails_on:
            raise MemoryError("no room for the image")
        return FakePhotoImage(image, master)

    monkeypatch.setattr(sys.modules["PIL.ImageTk"], "PhotoImage", photo)
    assert main(["sim", "--seconds", "5"], clock=clock) == 1
    [root] = fake_tk.roots
    assert root.destroyed
    assert len(shown) == fails_on
    assert "no room for the image" in capsys.readouterr().err

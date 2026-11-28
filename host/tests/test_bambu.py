"""Offline MQTT, rotation and rendering tests for the printer screen."""

import json
import ssl
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from matrixd import __main__ as cli
from matrixd.__main__ import build_rotation, load_settings
from matrixd.providers.bambu import BambuProvider, parse_report
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.scheduler import DEFAULT_SCREENS
from matrixd.screens.bambu import BambuScreen
from matrixd.screens.base import Context
from paho.mqtt.client import CallbackAPIVersion
from PIL import Image

NOW = datetime(2026, 11, 28, tzinfo=UTC)
PRINT_STATES = ("prepare", "running", "pause", "finish", "failed")
CONFIG = {"host": "printer.test", "serial": "TEST123", "access_code": "12345678"}
REPORT = "device/TEST123/report"
TRACK = (28, 28, 36)
GREEN = (0, 220, 90)
RED = (255, 45, 45)
AMBER = (255, 180, 0)
BLACK = (0, 0, 0)


def recorded_report(name):
    # The idle excerpt is from OpenBambuAPI's pushing.pushall recording.
    # The running report follows bambu-mcp's status example; the delta omits
    # the unchanged fields, as a P1 report does.
    return (Path(__file__).parent / "fixtures" / f"bambu_{name}.json").read_bytes()


def context(state=None, percent=None, minutes=None, age=None, *, stale=False):
    return Context(
        32,
        16,
        NOW,
        bambu={
            "state": state,
            "percent": percent,
            "remaining_minutes": minutes,
            "finished_age_s": age,
        },
        bambu_stale=stale,
    )


def report(client, payload, topic=REPORT):
    if isinstance(payload, dict):
        payload = json.dumps({"print": payload}).encode()
    client.on_message(client, None, SimpleNamespace(topic=topic, payload=payload))


def connected(client, reason=0):
    client.on_connect(client, None, None, reason, None)


@pytest.fixture
def mqtt_client():
    client = Mock()
    client.loop_start.return_value = 0
    return client


@pytest.fixture
def provider(clock, mqtt_client):
    result = BambuProvider(
        **CONFIG, client_factory=Mock(return_value=mqtt_client), clock=clock
    )
    yield result
    result.close()


def test_parse_recorded_snapshot_and_delta():
    idle = parse_report(recorded_report("idle_report"))
    assert idle == {"state": "IDLE", "percent": 0, "remaining_minutes": 0}
    initial = parse_report(recorded_report("running_report"))
    assert initial == {"state": "RUNNING", "percent": 45, "remaining_minutes": 120}
    assert parse_report(recorded_report("progress_delta"), initial) == (
        initial | {"percent": 46}
    )
    assert initial["percent"] == 45


@pytest.mark.parametrize(
    "payload",
    [
        b"\xff",
        b'{"print":',
        b"[" * 1500,
        b'{"print":{"mc_percent":' + b"1" * 4500 + b"}}",
        b"[]",
        b"null",
        b'{"info":{}}',
        b'{"print":[]}',
        b'{"print":{"gcode_state":[],"mc_percent":true,"mc_remaining_time":false}}',
        b'{"print":{"gcode_state":"unknown","mc_percent":1.5,"mc_remaining_time":-1}}',
    ],
)
def test_parse_ignores_malformed_or_unusable_reports(payload):
    assert parse_report(payload) is None


def test_parse_keeps_good_fields_and_clamps_percent():
    previous = {"state": "PREPARE", "percent": 5, "remaining_minutes": 20}
    assert parse_report(
        '{"print":{"gcode_state":"running","mc_percent":110,"mc_remaining_time":null}}',
        previous,
    ) == {"state": "RUNNING", "percent": 100, "remaining_minutes": 20}
    assert parse_report('{"print":{"mc_percent":-15}}', previous) == (
        previous | {"percent": 0}
    )


def test_mqtt_lifecycle(provider, mqtt_client):
    assert provider.stale
    assert mqtt_client.mock_calls == []
    assert provider.fetch() == context().bambu
    mqtt_client.username_pw_set.assert_called_once_with("bblp", "12345678")
    mqtt_client.tls_set.assert_called_once_with(cert_reqs=ssl.CERT_NONE)
    mqtt_client.tls_insecure_set.assert_called_once_with(True)
    mqtt_client.reconnect_delay_set.assert_called_once_with(min_delay=2, max_delay=60)
    mqtt_client.connect_async.assert_called_once_with("printer.test", 8883)
    provider.fetch()
    mqtt_client.loop_start.assert_called_once_with()
    connected(mqtt_client, reason=5)
    mqtt_client.subscribe.assert_not_called()
    mqtt_client.publish.assert_not_called()
    report(mqtt_client, recorded_report("running_report"))
    assert provider.stale

    connected(mqtt_client)
    mqtt_client.subscribe.assert_called_once_with(REPORT)
    args, kwargs = mqtt_client.publish.call_args
    assert not kwargs
    assert args[0] == "device/TEST123/request"
    assert json.loads(args[1]) == {
        "pushing": {"sequence_id": "0", "command": "pushall"}
    }
    report(mqtt_client, recorded_report("running_report"), "other/topic")
    report(mqtt_client, recorded_report("progress_delta"))
    report(mqtt_client, {"gcode_state": "unknown"})
    assert provider.stale
    report(mqtt_client, recorded_report("running_report"))
    assert not provider.stale
    report(mqtt_client, recorded_report("progress_delta"))
    value = provider.fetch()
    assert value == context("RUNNING", 46, 120).bambu
    value["percent"] = 2
    assert provider.fetch()["percent"] == 46

    mqtt_client.on_disconnect(mqtt_client, None, None, 1, None)
    assert provider.stale
    assert provider.fetch() == context().bambu
    connected(mqtt_client)
    assert mqtt_client.publish.call_count == 2
    assert provider.stale
    report(mqtt_client, {"gcode_state": "RUNNING"})
    assert provider.fetch() == context("RUNNING").bambu

    provider.close()
    provider.close()
    mqtt_client.disconnect.assert_called_once_with()
    mqtt_client.loop_stop.assert_called_once_with()
    connected(mqtt_client)
    report(mqtt_client, recorded_report("running_report"))
    assert provider.stale
    assert provider.fetch() == context().bambu
    mqtt_client.loop_start.assert_called_once_with()


def test_mqtt_factory_is_lazy_and_failures_stay_stale(clock, mqtt_client):
    factory = Mock(side_effect=[OSError("offline"), mqtt_client])
    provider = BambuProvider(**CONFIG, port=8884, clock=clock, client_factory=factory)
    factory.assert_not_called()
    try:
        assert provider.fetch() == context().bambu
        assert provider.stale
        clock.now += 60
        assert provider.fetch() == context().bambu
        assert factory.call_args.args == (CallbackAPIVersion.VERSION2,)
        mqtt_client.connect_async.assert_called_once_with("printer.test", 8884)
    finally:
        provider.close()


def test_unconfigured_provider_does_not_create_a_client():
    factory = Mock()
    provider = BambuProvider(client_factory=factory)
    assert provider.fetch() == context().bambu
    assert provider.stale
    provider.close()
    factory.assert_not_called()


@pytest.mark.parametrize("terminal", ["FINISH", "FAILED"])
def test_terminal_age_is_held_from_the_transition(
    provider, mqtt_client, clock, terminal
):
    provider.fetch()
    connected(mqtt_client)
    report(mqtt_client, {"gcode_state": terminal})
    assert provider.fetch()["finished_age_s"] == 0
    clock.now += 899
    report(mqtt_client, {"gcode_state": terminal, "mc_percent": 90})
    assert provider.fetch()["finished_age_s"] == 899
    screen = BambuScreen()
    assert screen.is_relevant(Context(32, 16, NOW, bambu=provider.fetch()))
    clock.now += 1
    assert not screen.is_relevant(Context(32, 16, NOW, bambu=provider.fetch()))
    report(mqtt_client, {"gcode_state": "IDLE"})
    assert provider.fetch()["finished_age_s"] is None
    report(mqtt_client, {"gcode_state": terminal})
    assert provider.fetch()["finished_age_s"] == 0
    other = "FINISH" if terminal == "FAILED" else "FAILED"
    clock.now += 1
    report(mqtt_client, {"gcode_state": other})
    assert provider.fetch()["finished_age_s"] == 0
    report(mqtt_client, {"gcode_state": "RUNNING"})
    assert provider.fetch()["finished_age_s"] is None


@pytest.mark.parametrize(
    ("state", "age", "stale", "relevant"),
    [
        ("PREPARE", None, False, True),
        ("RUNNING", None, False, True),
        ("PAUSE", None, False, True),
        ("FINISH", None, False, True),
        ("FAILED", 899.9, False, True),
        ("FINISH", 900, False, False),
        ("FAILED", 901, False, False),
        ("RUNNING", None, True, False),
        ("IDLE", None, False, False),
        ("unknown", None, False, False),
        (None, None, False, False),
    ],
)
def test_relevance(state, age, stale, relevant):
    assert BambuScreen().is_relevant(context(state, age=age, stale=stale)) is relevant


@pytest.mark.parametrize(
    ("minutes", "label"),
    [
        (None, "--"),
        (0, "<1m"),
        (59, "59m"),
        (60, "1h"),
        (62, "1h 02m"),
        (5999, "99h 59m"),
        (6000, "100h"),
        (7201, "120h"),
        (10**30, "999999h"),
    ],
)
def test_running_text_fits_at_full_progress(minutes, label):
    image = BambuScreen().render(context("RUNNING", 100, minutes))
    expected = Image.new("RGB", (32, 14))
    assert text_width("100%", NORMAL) <= 32
    assert text_width(label, TINY) <= 27
    text(expected, 16, 0, "100%", NORMAL, (255, 255, 255), align="center")
    text(expected, 16, 8, label, TINY, (0, 220, 255), align="center")
    assert image.crop((0, 0, 32, 14)).tobytes() == expected.tobytes()
    assert set(image.crop((0, 14, 32, 16)).get_flattened_data()) == {GREEN}


@pytest.mark.parametrize(
    ("state", "percent", "minutes", "colored", "color"),
    [
        ("PREPARE", 25, None, 8, AMBER),
        ("RUNNING", 50, 5999, 16, GREEN),
        ("PAUSE", 75, None, 24, AMBER),
        ("FINISH", 50, None, 32, GREEN),
        ("FAILED", None, None, 0, RED),
    ],
)
def test_screen_goldens_and_bar(state, percent, minutes, colored, color, golden):
    image = BambuScreen().render(context(state, percent, minutes))
    assert image.size == (32, 16)
    assert set(image.crop((0, 7, 32, 8)).get_flattened_data()) == {BLACK}
    assert set(image.crop((0, 13, 32, 14)).get_flattened_data()) == {BLACK}
    for y in (14, 15):
        assert [image.getpixel((x, y)) for x in range(32)] == (
            [color] * colored + [TRACK] * (32 - colored)
        )
    golden(image, f"bambu-{state.lower()}")


@pytest.mark.parametrize(
    ("state", "percent", "minutes", "label", "color", "filled", "fill"),
    [
        ("PREPARE", None, 7, "7m", (175, 245, 255), 0, AMBER),
        ("PREPARE", None, 0, "HEATING", (175, 245, 255), 0, AMBER),
        ("PAUSE", None, 120, "PAUSED", AMBER, 0, AMBER),
        ("FINISH", None, None, "100%", (175, 255, 195), 32, GREEN),
        ("FAILED", 25, None, "25%", (255, 185, 185), 8, RED),
        ("FAILED", None, None, "STOPPED", (255, 185, 185), 0, RED),
    ],
)
def test_status_labels_and_bar(state, percent, minutes, label, color, filled, fill):
    image = BambuScreen().render(context(state, percent, minutes))
    expected = Image.new("RGB", (32, 5))
    assert text_width(label, TINY) <= 27
    text(expected, 16, 0, label, TINY, color, align="center")
    assert image.crop((0, 8, 32, 13)).tobytes() == expected.tobytes()
    assert [image.getpixel((x, 14)) for x in range(32)] == (
        [fill] * filled + [TRACK] * (32 - filled)
    )


def config_file(tmp_path, table=""):
    path = tmp_path / "printer.toml"
    path.write_text(f"{table}\n[panel]\nwidth = 32\nheight = 16\n")
    return path


def test_bambu_config_defaults(tmp_path):
    expected = {"host": "", "serial": "", "access_code": "", "port": 8883}
    assert load_settings(config_file(tmp_path))["bambu"] == expected
    assert load_settings(config_file(tmp_path, "[bambu]"))["bambu"] == expected
    assert load_settings(cli.DEFAULT_CONFIG)["bambu"] == expected


@pytest.mark.parametrize(
    "table",
    [
        "bambu = false",
        '[bambu]\nhost = "printer.test"',
        '[bambu]\nserial = "TEST123"\naccess_code = "12345678"',
        "[bambu]\nhost = 10",
        "[bambu]\nserial = false",
        "[bambu]\naccess_code = 12345678",
        "[bambu]\nport = 0",
        "[bambu]\nport = 65536",
        "[bambu]\nport = true",
        "[bambu]\nport = 8883.0",
    ],
)
def test_bambu_invalid_config(tmp_path, table):
    with pytest.raises(ValueError, match=r"\[bambu\]"):
        load_settings(config_file(tmp_path, table))


def printer_settings(tmp_path):
    text = "\n".join(f'{key} = "{value}"' for key, value in CONFIG.items())
    return load_settings(config_file(tmp_path, f"[bambu]\n{text}\nport = 8884"))


def test_build_rotation_configs_and_skips_unconfigured_printer(tmp_path):
    assert "bambu" in DEFAULT_SCREENS
    settings = load_settings(config_file(tmp_path))
    assert "bambu" in settings["screens"]
    rotation = build_rotation(
        settings | {"screens": ["bambu"]}, 32, 16, None, lambda _: NOW
    )
    entry = next(entry for entry in rotation.entries if entry.name == "bambu")
    assert entry.optional == ("bambu",)
    assert entry.seconds(context("RUNNING")) == 8
    assert "bambu" not in rotation.providers
    assert not entry.screen.is_relevant(rotation.poll(0)[0])

    settings = printer_settings(tmp_path)
    assert settings["bambu"] == CONFIG | {"port": 8884}
    rotation = build_rotation(settings, 32, 16, None, lambda _: NOW)
    printer = rotation.providers["bambu"]
    assert isinstance(printer, BambuProvider)
    assert printer.stale
    printer.close()


@pytest.mark.parametrize("command", ["run", "sim"])
def test_cli_shuts_down_its_printer_provider(command, tmp_path, run, monkeypatch):
    text = "\n".join(f'{key} = "{value}"' for key, value in CONFIG.items())
    config = config_file(tmp_path, f'[rotation]\nscreens = ["bambu"]\n[bambu]\n{text}')
    printer = Mock(stale=True)
    printer.fetch.return_value = {}
    monkeypatch.setattr(cli, "BambuProvider", Mock(return_value=printer))
    opts = ["--out", str(tmp_path / "frames"), "--seconds", "0.1"]
    if command == "run":
        monkeypatch.setattr(cli, "stream", lambda *args: 0)
        opts = []
    assert run(command, "--config", str(config), *opts) == 0
    printer.close.assert_called_once_with()


def test_printer_appears_only_on_its_rotation_turn(provider, mqtt_client, tmp_path):
    settings = load_settings(config_file(tmp_path)) | {
        "screens": ["clock", "bambu"],
        "durations": {"clock": 2, "bambu": 1},
    }
    rotation = build_rotation(settings, 32, 16, {"bambu": provider}, lambda _: NOW)
    clock_frame = rotation.render(0).tobytes()
    connected(mqtt_client)
    report(mqtt_client, recorded_report("running_report"))
    assert rotation.render(1).tobytes() == clock_frame
    assert (
        rotation.render(2).tobytes()
        == BambuScreen().render(context("RUNNING", 45, 120)).tobytes()
    )
    assert rotation.render(3).tobytes() == clock_frame
    report(mqtt_client, {"gcode_state": "FINISH"})
    assert rotation.render(4).tobytes() == clock_frame
    assert not rotation.celebrating
    assert (
        rotation.render(5).tobytes()
        == BambuScreen().render(context("FINISH", 45, 120)).tobytes()
    )
    mqtt_client.on_disconnect(mqtt_client, None, None, 1, None)
    assert rotation.render(5.5).tobytes() == clock_frame


@pytest.mark.parametrize("state", PRINT_STATES)
def test_single_state_preview_exports_offline(state, tmp_path, run, monkeypatch):
    provider = Mock(side_effect=AssertionError("preview must not create a provider"))
    monkeypatch.setattr(cli, "BambuProvider", provider)
    config = config_file(tmp_path, '[bambu]\nhost = "printer.test"')
    out = tmp_path / "frames"
    assert (
        run(
            "sim",
            "--printer",
            state,
            "--out",
            str(out),
            "--config",
            str(config),
            "--scale",
            "1",
            "--seconds",
            "0.1",
        )
        == 0
    )
    [frame] = out.iterdir()
    with Image.open(frame) as image:
        assert image.size == (32, 16)
        assert image.getbbox()
    provider.assert_not_called()


def test_cycle_window_and_png_use_the_same_five_states(fake_tk, run, tmp_path):
    out = tmp_path / "frames"
    opts = ["sim", "--printer", "--scale", "1", "--fps", "1"]
    assert run(*opts, "--out", str(out)) == 0
    frames = sorted(out.iterdir())
    assert len(frames) % len(PRINT_STATES) == 0
    assert run(*opts, "--seconds", str(len(frames))) == 0
    [root] = fake_tk.roots
    assert len(root.shown) == len(frames)
    assert len({frame.tobytes() for frame in root.shown}) == len(PRINT_STATES)
    for expected, path in zip(root.shown, frames, strict=True):
        with Image.open(path) as image:
            assert image.tobytes() == expected.tobytes()

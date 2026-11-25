import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config.example.toml"


def load():
    with CONFIG.open("rb") as f:
        return tomllib.load(f)


def test_top_level_keys():
    cfg = load()
    assert cfg["serial_port"] == "auto"
    assert cfg["fps"] == 10
    assert cfg["brightness"] == 40
    assert cfg["control_port"] == 7337


def test_tables_have_their_keys():
    cfg = load()
    assert set(cfg["favorites"]) == {"nfl_team"}
    assert set(cfg["location"]) == {"lat", "lon", "units"}
    assert set(cfg["quiet_hours"]) == {"start", "end", "brightness"}
    assert set(cfg["ollama"]) == {"base_url"}
    assert set(cfg["agent_loop"]) == {"status_path"}
    assert set(cfg["rotation"]) == {"screens"}


def test_values_match_spec():
    cfg = load()
    assert cfg["favorites"]["nfl_team"] == "OWNER_FILL_ME"
    assert cfg["location"] == {"lat": 0.0, "lon": 0.0, "units": "imperial"}
    assert cfg["quiet_hours"] == {"start": "23:00", "end": "07:30", "brightness": 8}
    assert cfg["ollama"]["base_url"] == "http://localhost:11434"
    assert cfg["agent_loop"]["status_path"] == ""
    assert cfg["countdowns"] == [{"label": "EXAM", "at": "2026-12-10T08:00:00-06:00"}]
    assert cfg["rotation"]["screens"] == [
        "clock",
        "vitals",
        "local_ai",
        "weather",
        "countdowns",
        "nfl_next",
        "agent_loop",
    ]

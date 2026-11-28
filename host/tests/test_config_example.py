import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config.example.toml"

EXPECTED = {
    "serial_port": "auto",
    "fps": 10,
    "brightness": 100,
    "control_port": 7337,
    "panel": {"width": 32, "height": 16},
    "favorites": {"nfl_team": "PHI", "color": "00C828", "celebration": "eagle"},
    "location": {"lat": 0.0, "lon": 0.0, "units": "imperial"},
    "weather": {"url": "https://api.open-meteo.com/v1/forecast"},
    "quiet_hours": {"start": "23:00", "end": "07:30", "brightness": 8},
    "ollama": {"base_url": "http://localhost:11434", "vram_total_gb": 24},
    "bambu": {"host": "", "serial": "", "access_code": "", "port": 8883},
    "agent_loop": {"repo_path": "", "ralph_log_dir": ""},
    "countdowns": [{"label": "EXAM", "at": "2026-12-10T08:00:00-06:00"}],
    "rotation": {
        "screens": [
            "clock",
            "vitals",
            "local_ai",
            "sky",
            "weather",
            "countdowns",
            "nfl_next",
            "nfl_slate",
            "agent_loop",
            "bambu",
        ],
        "durations": {
            "clock": 10,
            "vitals_page": 5,
            "local_ai": 8,
            "sky": 10,
            "nfl_next_page": 4,
            "nfl_live_page": 5,
            "bambu": 8,
            "agent_loop": 8,
        },
    },
}


def test_config_example_matches_spec():
    with CONFIG.open("rb") as f:
        assert tomllib.load(f) == EXPECTED

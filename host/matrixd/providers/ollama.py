"""The models Ollama has loaded (GET /api/ps)."""

import json

from matrixd.providers.base import Provider
from matrixd.providers.web import get

# config.example.toml [ollama] base_url overrides it.
DEFAULT_BASE_URL = "http://localhost:11434"


def _size(value) -> int | None:
    """value if it is a byte count, else None."""
    return value if type(value) is int and value >= 0 else None


class OllamaProvider(Provider):
    """fetch() -> {"models": [{"name", "size", "size_vram"}, ...]}.

    Sizes are bytes; a missing or invalid one is None. After a failed read, such as an
    unreachable server, there are no models.
    """

    poll_interval = 3.0

    def __init__(self, base_url=DEFAULT_BASE_URL, *, urlopen=get, **kwargs):
        super().__init__(**kwargs)
        self._url = f"{base_url.rstrip('/')}/api/ps"
        self._urlopen = urlopen

    def empty(self) -> dict:
        return {"models": []}

    def on_failure(self, last_good: dict) -> dict:
        return self.empty()

    def read(self) -> dict:
        with self._urlopen(self._url, timeout=self.timeout) as reply:
            data = json.load(reply)
        models = data.get("models")
        if models is None:
            return self.empty()
        if not isinstance(models, list):
            raise TypeError("models is not a list")
        return {
            "models": [
                {
                    "name": model.get("name") or model.get("model"),
                    "size": _size(model.get("size")),
                    "size_vram": _size(model.get("size_vram")),
                }
                for model in models
                if isinstance(model, dict)
            ]
        }

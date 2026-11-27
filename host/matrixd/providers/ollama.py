"""The models Ollama has loaded (GET /api/ps)."""

import json
import urllib.request

from matrixd.providers.base import Provider

# config.example.toml [ollama] base_url overrides it.
DEFAULT_BASE_URL = "http://localhost:11434"


class OllamaProvider(Provider):
    """fetch() -> {"models": [{"name", "size", "size_vram"}, ...]}.

    Sizes are bytes; a missing one is None. After a failed read, such as an
    unreachable server, there are no models.
    """

    poll_interval = 3.0

    def __init__(
        self, base_url=DEFAULT_BASE_URL, *, urlopen=urllib.request.urlopen, **kwargs
    ):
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
        return {
            "models": [
                {
                    "name": model.get("name") or model.get("model"),
                    "size": model.get("size"),
                    "size_vram": model.get("size_vram"),
                }
                for model in data.get("models") or []
                if isinstance(model, dict)
            ]
        }

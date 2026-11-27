"""The clock, vitals and local_ai screens on the 32x16 panel (SPEC §5.6)."""

import io
import json
from datetime import datetime

import pytest
from matrixd.providers.gpu import NO_GPU
from matrixd.providers.ollama import OllamaProvider
from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import TINY
from matrixd.render.text import text
from matrixd.screens.base import WHITE, Context
from matrixd.screens.clock import Clock
from matrixd.screens.local_ai import LocalAi
from matrixd.screens.vitals import Vitals

GIB = 1024**3
SUNDAY = datetime(2026, 11, 22, 12, 34, 30)  # a Sunday

SYSTEM = {"cpu_percent": 42.0, "ram_used": 12 * GIB, "ram_total": 16 * GIB}
GPU = {"status": "ok", "util_percent": 87, "vram_used": 6 * GIB,
       "vram_total": 8 * GIB, "temp_c": 65}  # fmt: skip
NO_GPU_READING = {"status": NO_GPU}


def context(**values) -> Context:
    values = {"now": SUNDAY, "system": SYSTEM, "gpu": GPU, **values}
    return Context(width=32, height=16, **values)


def model(name, size=4 * GIB, size_vram=4 * GIB):
    return {"name": name, "size": size, "size_vram": size_vram}


def models(*entries):
    return {"models": list(entries)}


def region(image, box):
    return image.crop(box).tobytes()


# clock


@pytest.mark.parametrize(
    ("name", "now"),
    [
        ("clock_one_digit_colon_on", datetime(2026, 11, 22, 9, 5, 12)),
        ("clock_one_digit_colon_off", datetime(2026, 11, 22, 9, 5, 12, 500_000)),
        ("clock_two_digit_colon_on", datetime(2026, 11, 22, 12, 34, 45)),
        ("clock_two_digit_colon_off", datetime(2026, 11, 22, 12, 34, 45, 600_000)),
    ],
)
def test_clock_golden(golden, name, now):
    golden(Clock().render(context(now=now)), name)


@pytest.mark.parametrize(
    ("hour", "same_as"), [(0, 12), (13, 1), (23, 11), (12, 12)]
)  # fmt: skip
def test_clock_is_twelve_hour(hour, same_as):
    def render(h):
        return Clock().render(context(now=SUNDAY.replace(hour=h))).tobytes()

    assert render(hour) == render(same_as)


def test_clock_seconds_bar_grows_along_the_bottom_row():
    def lit(second):
        image = Clock().render(context(now=SUNDAY.replace(second=second)))
        return sum(image.getpixel((x, 15)) != (0, 0, 0) for x in range(32))

    assert (lit(0), lit(30), lit(59)) == (0, 16, 31)


def test_clock_is_always_relevant():
    assert Clock().is_relevant(context())
    assert isinstance(Clock().priority(context()), int)


# vitals


def vitals(page=0, **values):
    screen = Vitals()
    return screen.render(context(elapsed=page * screen.page_seconds, **values))


@pytest.mark.parametrize(
    ("name", "page", "values"),
    [
        ("vitals_gpu_page1", 0, {}),
        ("vitals_gpu_page2", 1, {}),
        ("vitals_no_gpu", 0, {"gpu": NO_GPU_READING}),
        ("vitals_gpu_stale_page1", 0, {"gpu_stale": True}),
        ("vitals_gpu_stale_page2", 1, {"gpu_stale": True}),
        (
            "vitals_over_99",
            0,
            {"system": {**SYSTEM, "cpu_percent": 100.0}},
        ),
    ],
)
def test_vitals_golden(golden, name, page, values):
    golden(vitals(page, **values), name)


def test_vitals_page_count_and_cycle():
    screen = Vitals()
    assert len(screen.pages(context())) == 2
    assert len(screen.pages(context(gpu=NO_GPU_READING))) == 1
    assert vitals(2).tobytes() == vitals(0).tobytes()
    assert vitals(1).tobytes() != vitals(0).tobytes()
    no_gpu = {"gpu": NO_GPU_READING}
    assert vitals(1, **no_gpu).tobytes() == vitals(0, **no_gpu).tobytes()


@pytest.mark.parametrize(
    "gpu", [{"status": None}, {"status": "ok", "util_percent": None, "temp_c": None}]
)
def test_vitals_missing_gpu_reading_looks_like_a_stale_one(gpu):
    for page in (0, 1):
        assert vitals(page, gpu=gpu).tobytes() == vitals(page, gpu_stale=True).tobytes()


def test_vitals_missing_reading_shows_dashes_and_an_empty_bar():
    image = vitals(system={})
    expected = new_canvas(32, 16)
    text(expected, 31, 2, "--", TINY, WHITE, "right")
    assert region(image, (12, 2, 32, 7)) == region(expected, (12, 2, 32, 7))


@pytest.mark.parametrize("value", [99.5, 100.0, 250.0])
def test_vitals_over_99_shows_99_with_a_full_bar(value):
    image = vitals(system={**SYSTEM, "cpu_percent": value})
    full = vitals(system={**SYSTEM, "cpu_percent": 99.0})
    assert image.tobytes() == full.tobytes()
    assert all(image.getpixel((x, 4)) != (0, 0, 0) for x in range(12, 24))


@pytest.mark.parametrize(
    "system",
    [
        {"cpu_percent": 42.0, "ram_used": None, "ram_total": 16 * GIB},
        {"cpu_percent": 42.0, "ram_used": 1, "ram_total": 0},
        {"cpu_percent": 42.0},
    ],
)
def test_vitals_unknown_ram(system):
    image = vitals(system=system, gpu=NO_GPU_READING)
    assert region(image, (12, 9, 24, 14)) == bytes(12 * 5 * 3)


def test_vitals_stale_system_shows_no_numbers():
    assert (
        vitals(system_stale=True, gpu=NO_GPU_READING).tobytes()
        == vitals(system={}, gpu=NO_GPU_READING).tobytes()
    )


def test_vitals_is_always_relevant():
    assert Vitals().is_relevant(context())
    assert isinstance(Vitals().priority(context()), int)


# local_ai

LONG_NAME = "qwen3-coder:30b"


@pytest.mark.parametrize(
    ("name", "model_name", "elapsed"),
    [
        ("local_ai_short", "phi3", 0),
        ("local_ai_long", LONG_NAME, 0),
        ("local_ai_long_scrolled", LONG_NAME, 3),
    ],
)
def test_local_ai_golden(golden, name, model_name, elapsed):
    ctx = context(ollama=models(model(model_name)), elapsed=elapsed)
    golden(LocalAi().render(ctx), name)


@pytest.mark.parametrize("ollama", [{}, {"models": []}])
def test_local_ai_hidden_without_models(ollama):
    assert not LocalAi().is_relevant(context(ollama=ollama))


def test_local_ai_relevant_with_a_model():
    ctx = context(ollama=models(model("phi3")))
    assert LocalAi().is_relevant(ctx)
    assert isinstance(LocalAi().priority(ctx), int)


def test_local_ai_shows_the_largest_model():
    small, large = model("small", size=1 * GIB), model("large", size=9 * GIB)
    both = LocalAi().render(context(ollama=models(small, large)))
    alone = LocalAi().render(context(ollama=models(large)))
    assert both.crop((0, 0, 32, 8)).tobytes() == alone.crop((0, 0, 32, 8)).tobytes()


@pytest.mark.parametrize(
    "entry", [model(None, size=None, size_vram=None), model(7, size=None)]
)
def test_local_ai_renders_a_model_with_odd_fields(entry):
    LocalAi().render(context(ollama=models(entry)))


@pytest.mark.parametrize(
    "entries",
    [
        # a string size next to an integer one, which max() cannot compare
        [{"name": "a", "size": GIB}, {"name": "b", "size": "4 GB"}],
        # a string size_vram, which the no-GPU sum() cannot add
        [{"name": "a", "size_vram": GIB}, {"name": "b", "size_vram": "4 GB"}],
    ],
)
def test_local_ai_renders_ollama_replies_with_invalid_sizes(entries):
    reply = io.BytesIO(json.dumps({"models": entries}).encode())
    provider = OllamaProvider(
        urlopen=lambda url, timeout: reply, submit=lambda job: job()
    )
    ctx = context(gpu=NO_GPU_READING, ollama=provider.fetch())
    assert len(ctx.models) == 2
    LocalAi().render(ctx)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, 0.75),  # NVML used / total
        ({"gpu_stale": True}, None),
        ({"gpu": {"status": None}}, None),
        ({"gpu": {"status": "ok", "vram_used": 1, "vram_total": 0}}, None),
    ],
)
def test_vram_fraction_with_a_gpu(values, expected):
    ctx = context(ollama=models(model("phi3", size_vram=24 * GIB)), **values)
    assert LocalAi().vram_fraction(ctx) == expected


@pytest.mark.parametrize(
    ("total_gb", "sizes", "expected"),
    [
        (24, [6 * GIB, 6 * GIB], 0.5),
        (8, [2 * GIB], 0.25),
        (24, [6 * GIB, None], 0.25),
        (24, [None], None),
        (0, [GIB], None),
    ],
)
def test_vram_fraction_without_a_gpu(total_gb, sizes, expected):
    entries = [model(f"m{n}", size_vram=size) for n, size in enumerate(sizes)]
    ctx = context(gpu=NO_GPU_READING, ollama=models(*entries))
    assert LocalAi(vram_total_gb=total_gb).vram_fraction(ctx) == expected


def test_vram_total_defaults_to_24_gb():
    ctx = context(gpu=NO_GPU_READING, ollama=models(model("phi3", size_vram=12 * GIB)))
    assert LocalAi().vram_fraction(ctx) == 0.5

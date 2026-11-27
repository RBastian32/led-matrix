"""The Snake rules, drawing and high score file."""

import json
import random

import pytest
from matrixd.snake import (
    DOWN,
    LEFT,
    MIN_STEP_S,
    RIGHT,
    START_STEP_S,
    UP,
    Game,
    draw,
    draw_over,
    load_best,
    save_best,
)


def game(width=32, height=16, food=(0, 0)):
    g = Game(width, height, random.Random(1))
    g.food = food
    return g


def test_starts_in_the_middle_heading_right_three_long():
    g = game()
    assert list(g.body) == [(16, 8), (15, 8), (14, 8)]
    assert g.direction == RIGHT
    assert g.score == 0
    assert not g.over


def test_the_board_follows_the_panel_size():
    g = Game(64, 32, random.Random(1))
    assert g.body[0] == (32, 16)
    assert 0 <= g.food[0] < 64
    assert 0 <= g.food[1] < 32


def test_food_never_starts_on_the_snake():
    for seed in range(200):
        g = Game(4, 1, random.Random(seed))
        assert g.food == (3, 0)


@pytest.mark.parametrize(
    "turns, head",
    [
        ([], (17, 8)),
        ([UP], (16, 7)),
        ([DOWN], (16, 9)),
    ],
)
def test_movement(turns, head):
    g = game()
    for direction in turns:
        g.turn(direction)
    g.step()
    assert g.body[0] == head
    assert len(g.body) == 3


def test_moving_left_after_turning_away_from_right():
    g = game()
    g.turn(UP)
    g.turn(LEFT)
    g.step()
    g.step()
    assert g.body[0] == (15, 7)


def test_eating_grows_scores_and_places_new_food():
    g = game(food=(17, 8))
    g.step()
    assert list(g.body) == [(17, 8), (16, 8), (15, 8), (14, 8)]
    assert g.score == 1
    assert g.food not in g.body


@pytest.mark.parametrize(
    "direction, steps", [(RIGHT, 15), (UP, 8), (DOWN, 7), (LEFT, None)]
)
def test_walls_kill_without_wrapping(direction, steps):
    g = game(food=(0, 15))
    if direction == LEFT:
        g.turn(UP)
        g.turn(LEFT)
        g.step()
        steps = 16
    else:
        g.turn(direction)
    for _ in range(steps):
        g.step()
        assert not g.over
    head = g.body[0]
    g.step()
    assert g.over
    assert g.body[0] == head


def test_running_into_itself_kills():
    g = game()
    g.body.extend([(13, 8), (12, 8)])
    for direction in (UP, LEFT, DOWN):
        g.turn(direction)
        g.step()
    assert g.over


def test_the_cell_the_tail_leaves_is_free():
    g = game()
    g.body.append((13, 8))  # four long: a 2x2 loop chases its own tail
    for direction in (UP, LEFT, DOWN, RIGHT, UP):
        g.turn(direction)
        g.step()
        assert not g.over


def test_a_reversal_is_ignored():
    g = game()
    g.turn(LEFT)
    g.step()
    assert g.body[0] == (17, 8)
    assert not g.over


def test_quick_presses_are_queued_one_per_step():
    g = game()
    g.turn(UP)
    g.turn(LEFT)
    g.turn(DOWN)
    heads = []
    for _ in range(3):
        g.step()
        heads.append(g.body[0])
    assert heads == [(16, 7), (15, 7), (15, 8)]


def test_a_reversal_of_a_queued_turn_is_ignored():
    g = game()
    g.turn(UP)
    g.turn(DOWN)
    g.step()
    g.step()
    assert g.body[0] == (16, 6)


def test_repeated_presses_do_not_fill_the_queue():
    g = game()
    for _ in range(10):
        g.turn(UP)
    g.turn(LEFT)
    g.step()
    g.step()
    assert g.body[0] == (15, 7)


def test_speed_rises_as_the_snake_eats():
    g = game()
    assert g.step_seconds == START_STEP_S
    g.food = (17, 8)
    g.step()
    assert g.step_seconds < START_STEP_S
    g.score = 10_000
    assert g.step_seconds == MIN_STEP_S


def test_filling_the_board_ends_the_game():
    g = Game(4, 1, random.Random(1))
    g.step()
    assert g.score == 1
    assert g.over
    assert g.food is None


def test_a_panel_too_narrow_for_the_snake_is_an_error():
    with pytest.raises(ValueError, match="at least 4"):
        Game(3, 16, random.Random(1))


def test_board_golden(golden):
    g = game(food=(24, 4))
    g.turn(UP)
    g.step()
    g.step()
    golden(draw(g), "snake_board")


def test_board_draws_without_food():
    g = game(food=None)
    assert draw(g).size == (32, 16)


def test_game_over_golden(golden):
    # The largest score a 32x16 board allows, so that nothing is clipped.
    golden(draw_over(32, 16, 509, 509), "snake_over")


def test_a_missing_high_score_file_is_zero(tmp_path):
    assert load_best(tmp_path / "none.json") == 0


def test_high_score_round_trip_creates_the_folder(tmp_path):
    path = tmp_path / "new" / "folder" / "snake.json"
    save_best(path, 42)
    assert load_best(path) == 42
    save_best(path, 43)
    assert load_best(path) == 43
    assert list(path.parent.iterdir()) == [path]  # no temporary file left


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b"\xff\xfe\x00",
        b"[1, 2]",
        b"{}",
        json.dumps({"best": "12"}).encode(),
        json.dumps({"best": -3}).encode(),
        json.dumps({"best": 1.5}).encode(),
        json.dumps({"best": True}).encode(),
        b"[" * 100_000,
    ],
)
def test_a_corrupt_high_score_file_is_zero(tmp_path, content):
    path = tmp_path / "snake.json"
    path.write_bytes(content)
    assert load_best(path) == 0
    save_best(path, 7)
    assert load_best(path) == 7

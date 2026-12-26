from datetime import date

import pytest

from src.main import parse_game, parse_scores


def test_parse_scores_empty():
    assert parse_scores(None) == {}
    assert parse_scores([]) == {}


def test_parse_scores_pairs():
    args = ["@u1", "10", "u2", "15.5"]
    result = parse_scores(args)
    assert result == {"u1": 10.0, "u2": 15.5}


def test_game_date_and_unrated_are_independent():
    players = ["@A", "2", "B", "1"]
    scores = {"A": 2, "B": 1}
    day = date(2024, 2, 29)
    assert parse_game(["8", *players]) == (8, None, True, scores)
    assert parse_game(["8", *players, "--unrated"]) == (8, None, False, scores)
    assert parse_game(["2024-02-29", "8", *players]) == (8, day, True, scores)
    assert parse_game(["29.02.2024", "8", "нерейтинговая", *players]) == (8, day, False, scores)


@pytest.mark.parametrize("value", ["nan", "inf", "-Infinity"])
def test_finite_scores_only(value):
    with pytest.raises(ValueError):
        parse_game(["8", "A", "1", "B", value])

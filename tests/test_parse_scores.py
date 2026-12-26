from datetime import date

import pytest

from src.main import parse_game, parse_scores
from src.game_scores import CORPORATIONS, PlayerScore


def test_parse_scores_empty():
    assert parse_scores(None) == {}
    assert parse_scores([]) == {}


def test_parse_scores_with_corporations():
    args = "@u1 10 Эколайн u2 15.5 Mining Guild".split()
    result = parse_scores(args)
    assert result == {"u1": PlayerScore(10, "ecoline"), "u2": PlayerScore(15.5, "mining_guild")}


@pytest.mark.parametrize("code,label", CORPORATIONS.items())
def test_corporation_codes_and_names(code, label):
    for text in (code, label.upper(), label.replace(" ", ""), label.replace(" ", "-")):
        assert parse_scores(["@Alice", "5", *text.split()]) == {"Alice": PlayerScore(5, code)}


def test_longest_russian_alias_and_player_named_like_corporation():
    scores = parse_scores("Helion 9 Сатурн Системс @Ecoline 7 ГИЛЬДИЯ ШАХТЕРОВ".split())
    assert scores == {"Helion": PlayerScore(9, "saturn_systems"), "Ecoline": PlayerScore(7, "mining_guild")}


def test_unknown_corporation_is_not_a_valid_result():
    with pytest.raises(ValueError):
        PlayerScore(10, "unknown")


def test_game_date_and_unrated_are_independent():
    players = "@A 2 Helion B 1 UNMI".split()
    scores = {"A": PlayerScore(2, "helion"), "B": PlayerScore(1, "unmi")}
    day = date(2024, 2, 29)
    assert parse_game(["8", *players]) == (8, None, True, scores)
    assert parse_game(["8", *players, "--unrated"]) == (8, None, False, scores)
    assert parse_game(["2024-02-29", "8", *players]) == (8, day, True, scores)
    assert parse_game(["29.02.2024", "8", "нерейтинговая", *players]) == (8, day, False, scores)


@pytest.mark.parametrize("value", ["nan", "inf", "-Infinity"])
def test_finite_scores_only(value):
    with pytest.raises(ValueError, match="очки игрока B"):
        parse_game(["8", "A", "1", "UNMI", "B", value, "Helion"])

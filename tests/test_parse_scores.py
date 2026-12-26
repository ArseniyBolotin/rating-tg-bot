from datetime import date

import pytest

from src.main import parse_game, parse_scores
from src.game_scores import CORPORATIONS, CORPORATION_HELP, PlayerScore


def test_parse_scores_empty():
    assert parse_scores(None) == {}
    assert parse_scores([]) == {}


@pytest.mark.parametrize("code,aliases", [
    ("credicor", "cc cred"), ("ecoline", "ecl eco"), ("helion", "hel heln"),
    ("interplanetary_cinematics", "cine ic ipc"), ("inventrix", "inv invt"),
    ("mining_guild", "mg ming"), ("phobolog", "pho phob"), ("saturn_systems", "sat ss"),
    ("teractor", "ter tera"), ("tharsis_republic", "thar tr"), ("thorgate", "tho"),
    ("unmi", "un unmi"),
])
def test_legacy_short_codes_and_help(code, aliases):
    assert f"{CORPORATIONS[code]} · {', '.join(aliases.split())}" in CORPORATION_HELP.splitlines()
    for alias in aliases.split():
        _, _, _, scores = parse_game(f"9 A 71.5 {alias.upper()} @B 73 Mining Guild".split())
        assert scores == {"A": PlayerScore(71.5, code), "B": PlayerScore(73, "mining_guild")}


def test_full_unmi_and_short_code_as_player_name():
    scores = parse_scores("cc 3 United Nations Mars Initiative @tr 1 THO".split())
    assert scores == {"cc": PlayerScore(3, "unmi"), "tr": PlayerScore(1, "thorgate")}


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

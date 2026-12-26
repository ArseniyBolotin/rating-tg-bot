from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg2
import pytest

from src import main
from src.game_scores import PlayerScore
from src.repository import db


def query(pool, sql):
    def run(conn):
        with conn, conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()
    return db.with_pool(pool, run)


def test_v06_preserves_history_and_allows_legacy_inserts(legacy_db):
    conn = legacy_db.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(Path("migrations/V05__plain_player_names.sql").read_text())
            cur.execute("INSERT INTO rating.games(group_id, game_id) VALUES ('g','old')")
            cur.execute("SELECT created_at, updated_at, increment FROM rating.games")
            original = cur.fetchone()
            cur.execute(Path("migrations/V06__game_details.sql").read_text())
            cur.execute("SELECT created_at, updated_at, increment FROM rating.games")
            assert cur.fetchone() == original
            cur.execute("INSERT INTO rating.games(group_id, game_id) VALUES ('g','new')")
            cur.execute("SELECT played_on, is_rated, generations FROM rating.games")
            assert cur.fetchall() == [(None, True, None)] * 2
        with pytest.raises(psycopg2.errors.CheckViolation), conn, conn.cursor() as cur:
            cur.execute("UPDATE rating.games SET generations = 0")
    finally:
        legacy_db.putconn(conn)


def test_v07_preserves_existing_corporations_and_unknowns(legacy_db):
    conn = legacy_db.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(Path("migrations/V05__plain_player_names.sql").read_text())
            cur.execute(Path("migrations/V06__game_details.sql").read_text())
            # The deployed database predates the public migrations.
            cur.execute("ALTER TABLE rating.game_scores ADD COLUMN nation text")
            cur.execute("""INSERT INTO rating.game_scores (group_id, game_id, user_id, score, nation)
                        VALUES ('g','old','A',12,'mining_guild'), ('g','old','B',7,NULL)""")
            cur.execute("SELECT * FROM rating.game_scores ORDER BY user_id")
            before = cur.fetchall()
            cur.execute(Path("migrations/V07__player_corporations.sql").read_text())
            cur.execute("SELECT * FROM rating.game_scores ORDER BY user_id")
            assert cur.fetchall() == before
    finally:
        legacy_db.putconn(conn)


@pytest.mark.asyncio
async def test_score_then_undo_backdated_unrated_game(migrated_db):
    pool = migrated_db
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=-123))
    context = SimpleNamespace(
        bot=AsyncMock(), application=SimpleNamespace(bot_data={"db_pool": pool})
    )
    context.args = "2024-06-15 9 Alice 63 Эколайн Bob 51 Mining Guild".split()
    await main.score(update, context)
    ratings = db.with_pool(pool, db.get_chat_ratings, "-123")
    changelog = "SELECT * FROM rating.ratings_changelog ORDER BY increment"
    previous = query(pool, changelog)
    assert len(previous) == 2 and ratings["Alice"] > ratings["Bob"]
    assert "15.06.2024" in context.bot.send_message.await_args.kwargs["text"]
    assert query(pool, "SELECT user_id, score, nation FROM rating.game_scores ORDER BY user_id") == [
        ("Alice", 63, "ecoline"), ("Bob", 51, "mining_guild"),
    ]

    context.args = "01.02.2024 11 нерейтинговая Alice 53 UNMI Guest 65 Saturn Systems".split()
    await main.score(update, context)
    assert query(pool, "SELECT played_on, generations, is_rated FROM rating.games ORDER BY increment") == [
        (date(2024, 6, 15), 9, True), (date(2024, 2, 1), 11, False),
    ]
    assert query(pool, """SELECT user_id, score, nation FROM rating.game_scores
        JOIN rating.games USING (group_id, game_id) WHERE NOT is_rated ORDER BY user_id""") == [
        ("Alice", 53, "unmi"), ("Guest", 65, "saturn_systems"),
    ]
    assert query(pool, changelog) == previous
    assert db.with_pool(pool, db.get_chat_ratings, "-123") == ratings

    await main.revert(update, context)
    assert "Нерейтинговая партия отменена" in context.bot.send_message.await_args.kwargs["text"]
    assert query(pool, "SELECT generations FROM rating.games") == [(9,)]
    assert query(pool, "SELECT nation FROM rating.game_scores ORDER BY user_id") == [
        ("ecoline",), ("mining_guild",),
    ]
    assert query(pool, changelog) == previous
    assert db.with_pool(pool, db.get_chat_ratings, "-123") == ratings
    await main.revert(update, context)
    assert query(pool, changelog) == []
    assert db.with_pool(pool, db.get_chat_ratings, "-123") == {}


def test_only_rated_games_count_in_each_season(migrated_db):
    pool = migrated_db
    scores = {"A": PlayerScore(1, "helion"), "B": PlayerScore(2, "inventrix")}
    ratings = {"A": 1480, "B": 1520}
    for season in (1, 2):
        db.with_pool(pool, db.save_game_results, "g", f"friendly{season}", scores, None, generations=8)
        assert db.with_pool(pool, db.end_season, "g") == (0, 0, {})
        db.with_pool(pool, db.save_game_results, "g", f"rated{season}", scores, ratings, generations=9)
        assert db.with_pool(pool, db.end_season, "g") == (season, 1, ratings)
        assert db.with_pool(pool, db.get_season_results, "g", season) == (1, ratings)

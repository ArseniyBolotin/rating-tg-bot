from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg2
import pytest

from src import main
from src.repository import db


MIGRATION = Path("migrations/V05__plain_player_names.sql").read_text()


@pytest.mark.asyncio
@pytest.mark.parametrize("first,second", [("@", ""), ("", "@")])
async def test_score_uses_one_history_with_or_without_at(migrated_db, first, second):
    chat_id = "123"
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=chat_id))
    context = SimpleNamespace(
        bot=AsyncMock(), application=SimpleNamespace(bot_data={"db_pool": migrated_db})
    )
    for prefix in (first, second):
        context.args = f"9 {prefix}Alice 3.3 UNMI {prefix}bob 2.2 Helion {prefix}cat 1.1 Ecoline".split()
        await main.score(update, context)
        text = context.bot.send_message.await_args.kwargs["text"]
        assert "@" not in text
        if prefix == first:
            previous = db.with_pool(migrated_db, db.get_chat_ratings, chat_id)
            assert set(previous) == {"Alice", "bob", "cat"}

    assert "?" not in text
    assert text.startswith("Alice 1524 -> ")
    current = db.with_pool(migrated_db, db.get_chat_ratings, chat_id)
    assert current.keys() == previous.keys()
    assert current["Alice"] > previous["Alice"]
    assert db.with_pool(migrated_db, db.revert_last_game, chat_id) == previous
    assert db.with_pool(migrated_db, db.get_chat_ratings, chat_id) == previous


def test_migration_preserves_games_seasons_ratings_and_poll_accounts(legacy_db):
    conn = legacy_db.getconn()
    try:
        # Seed V04 directly. The current bot's writes require newer migrations.
        with conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO rating.games(group_id, game_id) VALUES ('g','old'), ('g','new');
                INSERT INTO rating.game_scores(group_id, game_id, user_id, score)
                    VALUES ('g','old','@Alice',1), ('g','new','@Alice',2);
                INSERT INTO rating.ratings_changelog(group_id, user_id, season_number, rating)
                    VALUES ('g','@Alice',1,1550), ('g','@Alice',NULL,1510);
                INSERT INTO rating.seasons(group_id, season_number, games_count) VALUES ('g',1,1);
                INSERT INTO rating.season_results(group_id, season_number, user_id, rating)
                    VALUES ('g',1,'@Alice',1550);
                INSERT INTO rating.ratings(group_id, user_id, rating) VALUES ('g','@Alice',1510);
            """)
        db.upsert_poll_answer(conn, "p", "42", "@Alice", True)
        db.upsert_poll_answer(conn, "p", "43", None, False)
        with conn, conn.cursor() as cur:
            cur.execute("SELECT increment, updated_at FROM rating.ratings")
            original = cur.fetchone()
            cur.execute(MIGRATION)
            cur.execute("SELECT increment, updated_at FROM rating.ratings")
            assert cur.fetchone() == original
            cur.execute("SELECT user_id, username FROM rating.poll_answers ORDER BY user_id")
            assert cur.fetchall() == [("42", "Alice"), ("43", None)]
            cur.execute("SELECT game_id, user_id, score FROM rating.game_scores ORDER BY game_id")
            assert cur.fetchall() == [("new", "Alice", 2), ("old", "Alice", 1)]
            cur.execute("SELECT user_id, season_number, rating FROM rating.ratings_changelog ORDER BY increment")
            assert cur.fetchall() == [("Alice", 1, 1550), ("Alice", None, 1510)]
        assert db.get_ratings(conn, "g", ["Alice"]) == {"Alice": 1510}
        assert db.get_season_results(conn, "g", 1) == (1, {"Alice": 1550})
        assert db.retrieve_accepted_voters(conn, "p") == ["Alice"]
        for table, field in [
            ("game_scores", "user_id"), ("ratings", "user_id"),
            ("ratings_changelog", "user_id"), ("season_results", "user_id"),
            ("poll_answers", "username"),
        ]:
            with pytest.raises(psycopg2.errors.CheckViolation), conn, conn.cursor() as cur:
                cur.execute(f"UPDATE rating.{table} SET {field} = '@Alice'")
    finally:
        legacy_db.putconn(conn)


def test_conflicting_ratings_abort_migration_without_losing_data(legacy_db):
    conn = legacy_db.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO rating.games(group_id, game_id) VALUES ('g','first'), ('g','second');
                INSERT INTO rating.game_scores(group_id, game_id, user_id, score)
                    VALUES ('g','first','@Alice',1), ('g','second','Alice',2);
                INSERT INTO rating.ratings(group_id, user_id, rating)
                    VALUES ('g','@Alice',1500), ('g','Alice',1510);
            """)
        with pytest.raises(psycopg2.errors.UniqueViolation), conn, conn.cursor() as cur:
            cur.execute(MIGRATION)
        assert db.get_chat_ratings(conn, "g") == {"@Alice": 1500, "Alice": 1510}
        with conn, conn.cursor() as cur:
            cur.execute("SELECT user_id FROM rating.game_scores WHERE game_id='first'")
            assert cur.fetchone() == ("@Alice",)
    finally:
        legacy_db.putconn(conn)

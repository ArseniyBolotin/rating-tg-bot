"""Shared fixtures for season tests."""

import time
import uuid
import subprocess

import pytest
import psycopg2
from psycopg2 import pool as pg_pool

from src.repository import db


def _docker_available() -> bool:
    try:
        subprocess.check_output(["docker", "--version"])
        return True
    except Exception:
        return False


def _parse_docker_port(output: str) -> int:
    last = output.strip().split()[-1]
    return int(last.split(":")[-1])


@pytest.fixture(scope="session")
def postgres_container():
    if not _docker_available():
        pytest.skip("Docker is required for this test")

    container_name = f"rating-tg-bot-season-test-{uuid.uuid4().hex[:8]}"
    env = [
        "-e",
        "POSTGRES_PASSWORD=postgres",
        "-e",
        "POSTGRES_USER=postgres",
        "-e",
        "POSTGRES_DB=postgres",
    ]
    cmd = [
        "docker",
        "run",
        "-d",
        "-P",
        "--rm",
        "--name",
        container_name,
        *env,
        "postgres:16-alpine",
    ]
    container_id = subprocess.check_output(cmd, text=True).strip()

    try:
        port_out = subprocess.check_output(
            ["docker", "port", container_id, "5432/tcp"], text=True
        )
        host_port = _parse_docker_port(port_out)

        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                conn = psycopg2.connect(
                    user="postgres",
                    password="postgres",
                    host="127.0.0.1",
                    port=host_port,
                    database="postgres",
                )
                conn.close()
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("Postgres container did not become ready in time")

        yield {
            "host": "127.0.0.1",
            "port": host_port,
            "user": "postgres",
            "password": "postgres",
            "database": "postgres",
        }
    finally:
        try:
            subprocess.check_call(["docker", "rm", "-f", container_id])
        except Exception:
            pass


@pytest.fixture()
def db_pool(postgres_container):
    params = postgres_container
    pool = pg_pool.SimpleConnectionPool(
        minconn=1,
        maxconn=3,
        user=params["user"],
        password=params["password"],
        host=params["host"],
        port=params["port"],
        database=params["database"],
    )
    try:
        yield pool
    finally:
        pool.closeall()


def _run_sql_file(conn, path: str):
    with open(path, "r") as f:
        sql = f.read()
    with conn.cursor() as cur:
        cur.execute(sql)
        conn.commit()


@pytest.fixture()
def legacy_db(db_pool):
    """Schema immediately before nickname normalization."""
    conn = db_pool.getconn()
    try:
        # Clean up any existing schema first
        with conn.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS rating CASCADE")
            conn.commit()

        _run_sql_file(conn, "migrations/V01__init.sql")
        _run_sql_file(conn, "migrations/V02__polls.sql")
        _run_sql_file(conn, "migrations/V03__seasons.sql")
        _run_sql_file(conn, "migrations/V04__fix_changelog_trigger.sql")
        return db_pool
    finally:
        db_pool.putconn(conn)


@pytest.fixture()
def migrated_db(legacy_db):
    db.with_pool(legacy_db, _run_sql_file, "migrations/V05__plain_player_names.sql")
    db.with_pool(legacy_db, _run_sql_file, "migrations/V06__game_details.sql")
    db.with_pool(legacy_db, _run_sql_file, "migrations/V07__player_corporations.sql")
    return legacy_db


def seed_ratings(db_pool, group_id: str, rows: list[tuple[str, float]]):
    """Insert ratings directly into the database."""
    conn = db_pool.getconn()
    try:
        with conn.cursor() as cur:
            for user_id, rating in rows:
                cur.execute(
                    "INSERT INTO rating.ratings (group_id, user_id, rating) VALUES (%s, %s, %s)",
                    (group_id, user_id, rating),
                )
        conn.commit()
    finally:
        db_pool.putconn(conn)


def seed_games(db_pool, group_id: str, count: int):
    """Insert games directly into the database."""
    conn = db_pool.getconn()
    try:
        with conn.cursor() as cur:
            for i in range(count):
                game_id = f"game-{uuid.uuid4().hex[:8]}"
                cur.execute(
                    "INSERT INTO rating.games (group_id, game_id) VALUES (%s, %s)",
                    (group_id, game_id),
                )
        conn.commit()
    finally:
        db_pool.putconn(conn)

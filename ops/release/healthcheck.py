import sys
import time
from pathlib import Path

import psycopg2

from src.config import load_config

try:
    if time.time() - Path("/tmp/last-poll").stat().st_mtime > 90:
        sys.exit("No recent Telegram polling")
    db = load_config("config.ini").rating_db
    with psycopg2.connect(**vars(db), connect_timeout=3) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT season_number FROM rating.ratings_changelog LIMIT 0")
except FileNotFoundError:
    sys.exit("Waiting for Telegram polling")
except Exception as exc:
    sys.exit(type(exc).__name__)

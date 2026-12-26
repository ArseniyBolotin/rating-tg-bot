"""Run inside the built image with networking disabled and no real configuration."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.config import load_config
from src.main import parse_game, rating, season

assert os.geteuid() == 11001
assert not Path("config.ini").exists()
assert callable(rating) and callable(season)
assert Path("src/repository/sql/ratings/retrieve_chat_ratings.sql").is_file()
assert Path("migrations/V07__player_corporations.sql").is_file()
generations, day, rated, scores = parse_game("29.02.2024 9 нерейтинговая A 2 Эколайн B 1 Mining Guild".split())
assert generations == 9 and day.isoformat() == "2024-02-29" and not rated and len(scores) == 2
assert scores["A"].corporation == "ecoline" and scores["B"].corporation == "mining_guild"
for path in ("run_bot.py", "healthcheck.py"):
    compile(Path(path).read_text(), path, "exec")

with NamedTemporaryFile(mode="w") as config:
    config.write("""[telegram]
token = 123:offline
admin_usernames = @Alice, bob
[rating_db]
host = db
port = 5432
database = rating
user = test
password = offline
""")
    config.flush()
    parsed = load_config(config.name)
    assert parsed.telegram.admin_usernames == ["alice", "bob"]
    assert parsed.rating_db.database == "rating"
print("Runtime image passed offline checks")

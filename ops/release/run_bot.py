"""Use the upstream entrypoint without recording Telegram API URLs in logs."""
import logging
import re
import runpy
import sys
from pathlib import Path

from src.config import load_config

HEARTBEAT = Path("/tmp/last-poll")
TOKEN = load_config("config.ini").telegram.token
if not re.fullmatch(r"[0-9]+:[a-zA-Z0-9_-]+", TOKEN):
    raise SystemExit("Telegram token is missing or invalid")


class SafeFormatter(logging.Formatter):
    def format(self, record):
        return super().format(record).replace(TOKEN, "[redacted]")


class PollLog(logging.Handler):
    def emit(self, record):
        # httpx 0.28 logs the method, URL, HTTP version, status and reason.
        msg = record.getMessage()
        if "/getUpdates " in msg and " 200 OK" in msg:
            if not HEARTBEAT.exists():
                logging.info("Telegram polling active")
            HEARTBEAT.touch()
        elif record.levelno >= logging.WARNING:
            logging.warning("HTTP client warning")


def report_error(exc_type, exc, tb):
    logging.critical("Unhandled exception", exc_info=(exc_type, exc, tb))


sys.excepthook = report_error
handler = logging.StreamHandler()
handler.setFormatter(SafeFormatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
http = logging.getLogger("httpx")
http.setLevel(logging.INFO)
http.propagate = False
http.addHandler(PollLog())
HEARTBEAT.unlink(missing_ok=True)
runpy.run_module("src.main", run_name="__main__")

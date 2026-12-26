#!/usr/bin/env python3
"""Pull and activate one Mars release. Install separately on the host as root."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

ROOT = Path("/opt/mars")
STATE = Path("/var/lib/mars")
ENV = ROOT / ".env"
IMAGE = "ghcr.io/arseniybolotin/rating-tg-bot"
REPO = "ArseniyBolotin/rating-tg-bot"
LOCAL = "mars-rating:"
DOCKER = ["docker", "--config", "/etc/mars/ghcr"]
COMPOSE = ["docker", "compose"]


def run(*args, tag=None, timeout=180):
    env = os.environ.copy()
    env.pop("MARS_TAG", None)
    if tag:
        env["MARS_TAG"] = tag
    return subprocess.run(args, cwd=ROOT, stdin=subprocess.DEVNULL, env=env,
                          stdout=subprocess.PIPE, text=True, timeout=timeout,
                          check=True).stdout.strip()


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value)
    tmp.replace(path)


def valid_tag(text):
    if not re.fullmatch(r"[a-f0-9]{12}|[a-f0-9]{64}", text):
        raise ValueError("Invalid local release tag")
    return text


def current():
    matches = re.findall(r"^MARS_TAG=(.*)$", ENV.read_text(), re.M)
    if len(matches) != 1:
        raise ValueError("Expected one MARS_TAG in .env")
    return valid_tag(matches[0])


def persist(tag):
    data = re.sub(r"^MARS_TAG=.*$", "MARS_TAG=" + valid_tag(tag), ENV.read_text(), flags=re.M)
    write(ENV, data)


def image(ref):
    return json.loads(run("docker", "image", "inspect", ref))[0]


def pull(tag):
    ref = IMAGE + ":" + tag
    run(*DOCKER, "pull", "--quiet", ref, timeout=240)
    return image(ref)


def revision(info):
    labels = info["Config"]["Labels"]
    sha = labels["org.opencontainers.image.revision"]
    if (not re.fullmatch(r"[a-f0-9]{40}", sha)
            or labels.get("org.opencontainers.image.source") != "https://github.com/" + REPO
            or info["Os"] != "linux" or info["Architecture"] != "amd64"):
        raise ValueError("Unexpected release metadata")
    return sha


def main_head():
    url = f"https://api.github.com/repos/{REPO}/commits/main"
    with urllib.request.urlopen(url, timeout=15) as response:
        return json.load(response)["sha"]


def prepare(info):
    sha = revision(info)
    schema = info["Config"]["Labels"].get("io.mars.migrations", "")
    if (not re.fullmatch(r"[a-f0-9]{40}", schema)
            or schema != (STATE / "approved-migrations").read_text().strip()):
        raise RuntimeError(f"Review database migrations for {sha} before updating")
    pinned = pull(sha)
    digests = set(info["RepoDigests"]) & set(pinned["RepoDigests"])
    digests = [d for d in digests if re.fullmatch(re.escape(IMAGE) + r"@sha256:[a-f0-9]{64}", d)]
    if not digests or pinned["Id"] != info["Id"]:
        raise RuntimeError("Commit tag does not match release digest")
    tag = valid_tag(info["Id"].removeprefix("sha256:"))
    run("docker", "tag", info["Id"], LOCAL + tag)
    run("./deploy/smoke", LOCAL + tag, timeout=80)
    print(f"Preflight passed for {sha} {sorted(digests)[0]}", flush=True)
    return tag


def live():
    cid = run(*COMPOSE, "ps", "-aq", "bot")
    if len(cid.splitlines()) != 1:
        raise RuntimeError("Expected a single Mars bot container")
    return json.loads(run("docker", "container", "inspect", cid))[0]


def start(tag):
    expected = image(LOCAL + valid_tag(tag))["Id"]
    run(*COMPOSE, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
        "--wait", "--wait-timeout", "120", "bot", tag=tag, timeout=200)
    bot = live()
    if (bot["Image"] != expected or not bot["State"]["Running"]
            or bot["State"]["Health"]["Status"] != "healthy" or bot["RestartCount"]):
        raise RuntimeError("Release did not start cleanly")


def recover():
    pending = STATE / "pending"
    old = valid_tag(pending.read_text().strip())
    (STATE / "paused").touch()
    print(f"Restoring {old}. Updates paused.", flush=True)
    start(old)
    persist(old)
    pending.unlink()


def switch(old, new):
    # A pending record survives SIGKILL and a host reboot. Never run two pollers.
    pending = STATE / "pending"
    write(pending, old + "\n")
    try:
        run(*COMPOSE, "stop", "bot", timeout=70)
        backup = run("./deploy/backup", timeout=120)
        print(f"Backup: {backup}", flush=True)
        start(new)
        persist(new)
        write(STATE / "previous", old + "\n")
        pending.unlink()
    except Exception:
        recover()
        raise
    print(f"Activated {new}", flush=True)


def sync():
    if (STATE / "paused").exists():
        return
    old = current()
    info = pull("release")
    sha = revision(info)
    if info["Id"] == image(LOCAL + old)["Id"]:
        return
    if main_head() != sha:
        print("Waiting for release of current main")
        return
    bot = live()
    if not bot["State"]["Running"] or bot["Image"] != image(LOCAL + old)["Id"]:
        raise RuntimeError("Live container differs from configured bot")
    new = prepare(info)
    if main_head() == sha:
        switch(old, new)
    else:
        print("Newer commit arrived during preflight. Skipping stale release.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["sync", "status", "pause", "resume", "rollback"])
    cmd = parser.parse_args().command
    os.umask(0o077)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    paused = STATE / "paused"
    pending = STATE / "pending"
    previous = STATE / "previous"
    if cmd == "status":
        print(f"paused={paused.exists()} pending={pending.exists()} configured={current()}")
        if previous.exists():
            print("previous=" + previous.read_text().strip())
        bot = live()
        print("live=" + revision(image(bot["Image"])), "health=" + bot["State"]["Health"]["Status"],
              "restarts=" + str(bot["RestartCount"]))
        return
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if pending.exists():
            recover()
            return
        if cmd == "pause":
            paused.touch()
        elif cmd == "rollback":
            old, target = current(), valid_tag(previous.read_text().strip())
            image(LOCAL + target)
            if old == target:
                raise RuntimeError("No previous version to restore")
            paused.touch()
            switch(old, target)
        else:
            if cmd == "resume":
                paused.unlink(missing_ok=True)
            sync()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Mars release failed: {exc}")

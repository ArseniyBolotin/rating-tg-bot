import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import mars_release as release


OLD = "a" * 12
NEW = "b" * 64
REV = "c" * 40
SCHEMA = "d" * 40


def candidate():
    return {
        "Id": "sha256:" + NEW,
        "Os": "linux",
        "Architecture": "amd64",
        "RepoDigests": [release.IMAGE + "@sha256:" + "1" * 64],
        "Config": {"Labels": {
            "org.opencontainers.image.source": "https://github.com/" + release.REPO,
            "org.opencontainers.image.revision": REV,
            "io.mars.migrations": SCHEMA,
        }},
    }


class TestRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key, value in [("STATE", self.root), ("ENV", self.root / ".env")]:
            p = patch.object(release, key, value)
            p.start()
            self.addCleanup(p.stop)
        release.ENV.write_text("OTHER=keep\nMARS_TAG=" + OLD + "\n")
        (self.root / "approved-migrations").write_text(SCHEMA + "\n")
        for key in ("run", "image", "pull", "live", "main_head", "start"):
            p = patch.object(release, key)
            setattr(self, key, p.start())
            self.addCleanup(p.stop)
        self.pull.return_value = candidate()
        self.main_head.return_value = REV
        self.image.return_value = {"Id": "sha256:" + "a" * 64}
        self.live.return_value = {"Image": self.image.return_value["Id"], "State": {"Running": True}}

    def test_release(self):
        release.sync()
        self.assertEqual(self.pull.call_args_list, [call("release"), call(REV)])
        self.assertEqual(self.run.call_args_list[-2].args[-2:], ("stop", "bot"))
        self.assertEqual(self.run.call_args_list[-1].args, ("./deploy/backup",))
        self.start.assert_called_once_with(NEW)
        self.assertEqual(release.ENV.read_text(), "OTHER=keep\nMARS_TAG=" + NEW + "\n")
        self.assertEqual((self.root / "previous").read_text().strip(), OLD)
        self.assertFalse((self.root / "pending").exists())

    def test_repeated_sync(self):
        self.image.return_value = candidate()
        release.sync()
        self.main_head.assert_not_called()
        self.run.assert_not_called()

    def test_stale_before_or_during_checks(self):
        for responses in [["0" * 40], [REV, "f" * 40]]:
            self.main_head.side_effect = responses
            release.sync()
            self.start.assert_not_called()
            self.assertFalse(any("stop" in c.args for c in self.run.call_args_list))

    def test_unknown_schema_or_wrong_source(self):
        for key in ("io.mars.migrations", "org.opencontainers.image.source"):
            info = candidate()
            info["Config"]["Labels"][key] = "unexpected"
            with self.assertRaises((ValueError, RuntimeError)):
                release.prepare(info)
        self.run.assert_not_called()

    def test_digest_mismatch(self):
        self.pull.return_value["RepoDigests"] = []
        with self.assertRaises(RuntimeError):
            release.prepare(candidate())
        self.run.assert_not_called()

    def test_failed_healthcheck_restores_previous_and_pauses(self):
        self.start.side_effect = [RuntimeError("unhealthy"), None]
        with self.assertRaisesRegex(RuntimeError, "unhealthy"):
            release.switch(OLD, NEW)
        self.assertEqual(self.start.call_args_list, [call(NEW), call(OLD)])
        self.assertEqual(release.current(), OLD)
        self.assertTrue((self.root / "paused").exists())
        self.assertFalse((self.root / "pending").exists())
        release.sync()
        self.pull.assert_not_called()

    def test_backup_failure(self):
        self.run.side_effect = ["", RuntimeError("no dump")]
        with self.assertRaisesRegex(RuntimeError, "no dump"):
            release.switch(OLD, NEW)
        self.start.assert_called_once_with(OLD)
        self.assertEqual(release.current(), OLD)

    def test_interrupted_switch(self):
        release.persist(NEW)
        (self.root / "pending").write_text(OLD + "\n")
        with patch("sys.argv", ["mars", "sync"]):
            release.main()
        self.start.assert_called_once_with(OLD)
        self.assertEqual(release.current(), OLD)
        self.assertTrue((self.root / "paused").exists())
        self.pull.assert_not_called()

    def test_manual_rollback(self):
        release.persist(NEW)
        (self.root / "previous").write_text(OLD + "\n")
        with patch("sys.argv", ["mars", "rollback"]):
            release.main()
        self.start.assert_called_once_with(OLD)
        self.assertTrue((self.root / "paused").exists())
        self.assertEqual(release.current(), OLD)
        self.assertEqual((self.root / "previous").read_text().strip(), NEW)

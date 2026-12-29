"""Credential-free run identity and local supervisor checks."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
sys.path.insert(0, str(EXAMPLES))
import ci_watch

REPO = "owner/repository"
SHA = "ab" * 32


def run_row(i, sha=SHA, conclusion="success"):
    return dict(databaseId=i, url=f"https://github.com/{REPO}/actions/runs/{i}",
                headSha=sha, status="completed", conclusion=conclusion, attempt=1)


class Watch(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.gh = self.root / "fake gh"
        self.gh.write_text(f"#!{sys.executable}\n" + """
from pathlib import Path
import json
import sys
_, command, action, ident, flag, repo, option, fields = sys.argv
assert [command, action, flag, repo, option] == [
    "run", "view", "--repo", "github.com/owner/repository", "--json"]
root = Path(__file__).parent
with (root / "calls").open("a") as log:
    print(ident, file=log)
path = root / ident
rows = json.loads(path.read_text())
print(json.dumps(rows[0]))
if len(rows) > 1:
    path.write_text(json.dumps(rows[1:]))
""")
        self.gh.chmod(0o700)
        self.rows(1, run_row(1))
        self.rows(2, run_row(2))

    def rows(self, i, *rows):
        (self.root / str(i)).write_text(json.dumps(rows))

    def test_wait_and_confirm(self):
        self.rows(1, dict(run_row(1), status="queued", conclusion=""), run_row(1))
        with patch.object(ci_watch, "POLL_SECONDS", 0):
            result = ci_watch.watch_ci(self.gh, REPO, SHA, [1, 2])
        self.assertEqual(result, dict(ci="success", repo=REPO, sha=SHA, run_ids=[1, 2]))
        self.assertEqual((self.root / "calls").read_text().splitlines(), ["1", "2", "1", "1", "2"])

    def test_failure(self):
        self.rows(2, run_row(2, conclusion="failure"))
        self.assertEqual(ci_watch.watch_ci(self.gh, REPO, SHA, [1, 2])["ci"], "failure")

    def test_untrusted_or_changed(self):
        for rows in ([run_row(1, "c" * 64)], [run_row(2)], [dict(run_row(1), databaseId=True)],
                     [dict(run_row(1), url="https://github.com/other/repo/actions/runs/1")],
                     [run_row(1), run_row(1, "d" * 64)], [run_row(1), dict(run_row(1), attempt=2)],
                     [run_row(1, conclusion="skipped")], [{}]):
            with self.subTest(rows=rows):
                self.rows(1, *rows)
                self.assertEqual(ci_watch.watch_ci(self.gh, REPO, SHA, [1])["ci"], "unknown")

    def test_errors(self):
        for gh in (self.root / "missing", "/usr/bin/false"):
            self.assertEqual(ci_watch.watch_ci(gh, REPO, SHA, [1])["ci"], "unknown")
        with patch.object(ci_watch, "DEADLINE_SECONDS", 0):
            self.assertEqual(ci_watch.watch_ci(self.gh, REPO, SHA, [1])["ci"], "unknown")
        for ids in ([], [0], [True], [1, 1], [1.5], list(range(1, 18))):
            with self.assertRaises(ValueError):
                ci_watch.watch_ci(self.gh, REPO, SHA, ids)
        self.assertFalse((self.root / "calls").exists())

    def test_cli_multiple_runs(self):
        sha = SHA[:40]
        for i in (1, 2):
            self.rows(i, run_row(i, sha))
        cli = [sys.executable, EXAMPLES / "async_host.py", "--state", self.root / "state"]
        task = ["--task", "ci-1"]
        submitted = subprocess.check_output(
            [*cli, "watch-ci", *task, "--gh", self.gh, "--repo", REPO,
             "--sha", sha, "--run-id", "1", "--run-id", "2"], timeout=10)
        self.assertEqual(json.loads(submitted), dict(task="ci-1", lifecycle="running"))
        waited = subprocess.check_output([*cli, "wait", *task, "--timeout", "10"], timeout=15)
        self.assertEqual(json.loads(waited), dict(task="ci-1", lifecycle="finished", ci="success",
                                                repo=REPO, sha=sha, run_ids=[1, 2]))


if __name__ == "__main__":
    unittest.main()

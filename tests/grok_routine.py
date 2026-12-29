"""Offline checks for private configuration and single-attempt delivery."""

from contextlib import redirect_stderr, redirect_stdout
import http.client
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from grok_routine import deliver, load_config

CONFIG = {"url": "https://routine.example.invalid/unique?x=1", "key": "sensitive"}
EVENT = {"task": "demo", "action": "investigate", "ci": "failure"}


class Routine(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "config"
        self.path.write_text(json.dumps(CONFIG))
        self.path.chmod(0o600)

    def test_private_file(self):
        self.assertEqual(load_config(self.path), CONFIG)
        with patch("os.getuid", return_value=os.getuid() + 1), self.assertRaises(ValueError):
            load_config(self.path)
        link = self.path.with_name("link")
        link.symlink_to(self.path)
        fifo = self.path.with_name("fifo")
        os.mkfifo(fifo, 0o600)
        for path in (link, fifo, self.path.parent):
            with self.subTest(path=path), self.assertRaises(ValueError):
                load_config(path)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            load_config(self.path)

    def test_reject_invalid_without_disclosure(self):
        for raw in [
            json.dumps(CONFIG) + " " * 4096, '{"key":"sensitive","key":"a","url":"https://host/"}',
            json.dumps(dict(CONFIG, key="sensitive\r\nX: test")), json.dumps(dict(CONFIG, extra=1)),
            *(json.dumps(dict(CONFIG, url=u)) for u in (
                "http://host/", "https://u:p@host/", "https://host/#fragment",
                "https://host:65536/", "https://host/\n", "https:///nohost")),
        ]:
            self.path.write_text(raw)
            with self.assertRaisesRegex(ValueError, "^invalid routine configuration$"):
                load_config(self.path)

    def test_direct_post(self):
        for status in (200, 201, 204, 301, 307, 400, 401, 429, 503):
            with self.subTest(status=status), patch("http.client.HTTPSConnection") as https:
                connection = https.return_value
                response = connection.getresponse.return_value.__enter__.return_value
                response.status = status
                self.assertEqual(deliver(CONFIG, EVENT), "accepted" if status == 200 else "rejected")
                https.assert_called_once_with("routine.example.invalid", None, timeout=10)
                connection.request.assert_called_once_with(
                    "POST", "/unique?x=1", body=json.dumps(EVENT, separators=(",", ":")).encode(),
                    headers={"Authorization": "Bearer sensitive", "Content-Type": "application/json"})
                connection.close.assert_called_once()

    def test_ambiguous_transport(self):
        for error in (TimeoutError("sensitive"), http.client.BadStatusLine("sensitive")):
            capture = StringIO()
            with patch("http.client.HTTPSConnection") as https, redirect_stderr(capture), redirect_stdout(capture):
                connection = https.return_value
                connection.getresponse.side_effect = error
                self.assertEqual(deliver(CONFIG, EVENT), "unknown")
                connection.request.assert_called_once()
                connection.close.assert_called_once()
            self.assertEqual(capture.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

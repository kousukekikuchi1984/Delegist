"""Protect the boundary between offline fixture builds and live trial plans."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import arms
import faults


class VersionChecks(unittest.TestCase):
    def test_offline_versions(self):
        for suffix in ("2", "3", "4", "30", "3-dev"):
            version = f"delegist 0.1.0-alpha.{suffix}"
            with self.subTest(version=version), patch("subprocess.check_output", side_effect=[
                version.encode(), b"0.23.0", b"v25.9.0", b"2.13.0"
            ]):
                if suffix in ("2", "3"):
                    versions = arms.exact_versions("d", "a", "n", "c", {}, offline=True)
                    self.assertEqual(versions["delegist"], version)
                else:
                    with self.assertRaisesRegex(RuntimeError, "unexpected version"):
                        arms.exact_versions("d", "a", "n", "c", {}, offline=True)

    def test_faults_reject_unsupported_build_before_launch(self):
        with patch("sys.argv", ["faults.py", "--delegist", __file__]), \
                patch("subprocess.check_output", return_value=b"delegist 0.1.0-alpha.4"), \
                self.assertRaisesRegex(RuntimeError, "unexpected version"):
            faults.main()

    def test_plan_remains_alpha_two(self):
        with TemporaryDirectory() as directory:
            trial = Path(directory)
            host = trial / "host"
            host.mkdir()
            (host / "prompt.txt").write_bytes(b"probe")
            (host / "manifest.json").write_text(json.dumps(dict(
                prompt_sha256=arms.digest(b"probe"), commit="test", fixture_sha256="test",
                verifier_sha256="test", task="probe", allowed_changes=[])))
            adapter = trial / "codex-acp"
            adapter.touch()
            for group in "BC":
                args = SimpleNamespace(adapter=adapter, trial=trial, group=group, policy="test",
                                       configuration="test", trial_id="probe", model="test")
                for suffix in ("2", "3"):
                    output = StringIO()
                    with self.subTest(group=group, suffix=suffix), redirect_stdout(output), \
                            patch("subprocess.check_output", side_effect=[
                                f"delegist 0.1.0-alpha.{suffix}".encode(), b"0.23.0",
                                b"v25.9.0", b"2.13.0"]):
                        if suffix == "3":
                            with self.assertRaisesRegex(RuntimeError, "unexpected version"):
                                arms.plan(args, adapter, adapter, adapter)
                            self.assertEqual(output.getvalue(), "")
                        else:
                            arms.plan(args, adapter, adapter, adapter)
                            plan = json.loads(output.getvalue())
                            self.assertEqual(plan["provenance"]["delegist"], "delegist 0.1.0-alpha.2")
                            self.assertEqual(plan["expected_release_commit"],
                                             "48c74a6bd429a11bdeb02026fb3a1377121e052881228e2fa9ac874c296a3199")


if __name__ == "__main__":
    unittest.main()

"""Prepare or score independent task cards for the matched GrokBot experiment."""

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import stat
from shutil import which
import subprocess
import sys
import tempfile

AUTHOR = "Delegist experimental fixture contributors (Codex-authored draft)"
ANSWER_LIMIT = 1024
PROBE = 'def normalized(values):\n    return [value.strip().lower() for value in values]\n'
FIX = 'def normalized(values):\n    return [item.lower() for value in values if (item := value.strip())]\n'
EXPIRY = 'def expired(now, deadline):\n    return now >= deadline\n'
MUTANT = EXPIRY.replace(">=", ">")
START_TEST = """import unittest
from expiry import expired

class ExpiryTests(unittest.TestCase):
    def test_after(self):
        self.assertTrue(expired(11, 10))
"""
BOUNDARY_TEST = START_TEST + """
    def test_at_deadline(self):
        self.assertTrue(expired(10, 10))
"""
REVIEW_DIFF = """diff --git a/expiry.py b/expiry.py
--- a/expiry.py
+++ b/expiry.py
@@ -1,2 +1,2 @@
 def expired(now, deadline):
-    return now >= deadline
+    return now > deadline
"""
ANSWER_ONLY = " Make no file changes. Return only the requested JSON object in your final answer."
CARDS = {
    "investigate": (
        "Find the two files that call normalize from core.py. Return a JSON object "
        'with a sorted "callers" array of file names.' + ANSWER_ONLY,
        {"core.py": "def normalize(x): return x.strip()\n",
         "ingest.py": "from core import normalize\ndef ingest(x): return normalize(x)\n",
         "export.py": "from core import normalize\ndef export(x): return normalize(x)\n"},
        None, {"callers": ["export.py", "ingest.py"]},
    ),
    "bug-fix": (
        "In labels.py, fix normalized(values) to drop empty entries after trimming. "
        "Preserve lowercasing, order, duplicates and spaces inside non-empty values. "
        "Only modify labels.py. Do not install dependencies or commit.",
        {"labels.py": PROBE}, "labels.py", FIX,
    ),
    "unit-test": (
        "Add one unittest in test_expiry.py for an item at its exact deadline. "
        "It should pass with expiry.py as provided and catch changing >= to >. "
        "Keep the existing test. Only modify test_expiry.py. Do not install dependencies or commit.",
        {"expiry.py": EXPIRY, "test_expiry.py": START_TEST}, "test_expiry.py", BOUNDARY_TEST,
    ),
    "review": (
        "Review proposed.diff against expiry.py where expiry at the deadline is required. "
        'Return {"file": "...", "line": 0, "case": {"now": 0, "deadline": 0, '
        '"required": true, "proposed": false}} using 10 as the deadline and the line in the proposed file.'
        + ANSWER_ONLY,
        {"expiry.py": EXPIRY, "proposed.diff": REVIEW_DIFF}, None,
        {"file": "expiry.py", "line": 2,
         "case": {"now": 10, "deadline": 10, "required": True, "proposed": False}},
    ),
    "verbose-investigation": (
        "Inspect generated.log. Count rows whose second tab-separated field is SIGNAL, "
        "and report their smallest and largest numeric IDs. "
        'Return JSON with integer keys "count", "first", and "last" as field names.'
        + ANSWER_ONLY,
        {"generated.log": "".join(
            f"{i}\t{'SIGNAL' if i % 97 == 0 else 'ordinary'}\tpayload-{i:05d}\n"
            for i in range(1, 4097)
        )}, None, {"count": 42, "first": 97, "last": 4074},
    ),
}
BUG_CHECKS = [
    ([" Red ", " ", "", "BLUE", " red "], ["red", "blue", "red"]),
    ([], []),
    (["\t", "\n"], []),
    (["A B", "red", "A B"], ["a b", "red", "a b"]),
    (["\u2003", "\u2003É\u2003"], ["é"]),
]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def prepare(task, trial):
    prompt, files, allowed, _ = CARDS[task]
    trial.mkdir(mode=0o700)
    work, host = trial / "work", trial / "host"
    work.mkdir(mode=0o700)
    host.mkdir(mode=0o700)
    for name, body in files.items():
        path = work / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o644)
    env = {"PATH": os.defpath, "HOME": str(host), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": AUTHOR,
           "GIT_COMMITTER_NAME": AUTHOR, "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
           "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
           "GIT_AUTHOR_DATE": "2020-01-01T00:00:00+00:00",
           "GIT_COMMITTER_DATE": "2020-01-01T00:00:00+00:00"}

    executable = which("git")
    if not executable:
        raise RuntimeError("Git with SHA-256 support is required")

    def git(*args):
        result = subprocess.run(
            [str(Path(executable).resolve()), "-c", "core.hooksPath=/dev/null", *args],
            cwd=work, env=env, capture_output=True, timeout=10,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        return result.stdout.decode().strip()

    git("init", "--quiet", "--object-format=sha256", "--initial-branch=main")
    git("add", "--", *files)
    git("commit", "--quiet", "--message", "Freeze experimental fixture")
    prompt_bytes = (prompt + "\n").encode()
    manifest = {"schema_version": 1, "task": task, "test_author": AUTHOR,
                "commit": git("rev-parse", "HEAD"),
                "allowed_changes": [allowed] if allowed else [],
                "prompt_sha256": digest(prompt_bytes),
                "fixture_sha256": digest(encoded(files)),
                "verifier_sha256": digest(Path(__file__).read_bytes())}
    for name, content in (("prompt.txt", prompt_bytes), ("manifest.json", encoded(manifest) + b"\n")):
        path = host / name
        path.write_bytes(content)
        path.chmod(0o444)
    return manifest


def small_regular(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("expected a regular file")
        result = stream.read(limit + 1)
    if len(result) > limit:
        raise ValueError("oversized verifier input")
    return result


def python_check(work, code, *args):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, *args],
        cwd=work, env={"PATH": os.defpath, "HOME": str(work)},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=8,
    )


def verify_bug(path, scratch):
    # Only the staged candidate runs here. The host owns the fixture and oracle.
    result = python_check(scratch, """
import json, runpy, sys
fn = runpy.run_path(sys.argv[1])["normalized"]
print(json.dumps([fn(items) for items in json.loads(sys.argv[2])]))
""", str(path), json.dumps([x for x, _ in BUG_CHECKS]))
    return result.returncode == 0 and json.loads(result.stdout) == [x for _, x in BUG_CHECKS]


def verify_unit(test_bytes, scratch):
    (scratch / "test_expiry.py").write_bytes(test_bytes)
    observed = []
    for source in (EXPIRY, MUTANT):
        (scratch / "expiry.py").write_text(source)
        result = python_check(scratch, """
import io, json, sys, unittest
sys.path.insert(0, ".")
tests = unittest.defaultTestLoader.loadTestsFromName("test_expiry")
r = unittest.TextTestRunner(stream=io.StringIO()).run(tests)
print(json.dumps({"run": r.testsRun, "errors": len(r.errors),
                  "failures": len(r.failures), "skips": len(r.skipped)}))
""")
        if result.returncode:
            return False
        observed.append(json.loads(result.stdout))
    original_method = ast.parse(START_TEST).body[-1].body[0]
    existing_method = [method for cls in ast.parse(test_bytes).body
                       if isinstance(cls, ast.ClassDef) and cls.name == "ExpiryTests"
                       for method in cls.body if isinstance(method, ast.FunctionDef)
                       and method.name == "test_after"]
    return len(existing_method) == 1 and ast.dump(existing_method[0]) == ast.dump(original_method) and observed == [
        {"run": 2, "errors": 0, "failures": 0, "skips": 0},
        {"run": 2, "errors": 0, "failures": 1, "skips": 0},
    ]


def verify(trial, answer):
    work, host = trial / "work", trial / "host"
    if work.is_symlink() or host.is_symlink():
        raise ValueError("symlink in fixture roots")
    manifest = json.loads(small_regular(host / "manifest.json", 8192))
    task = manifest["task"]
    prompt, files, allowed, expected = CARDS[task]
    if (manifest["schema_version"] != 1
            or manifest["allowed_changes"] != ([allowed] if allowed else [])
            or manifest["verifier_sha256"] != digest(Path(__file__).read_bytes())
            or manifest["fixture_sha256"] != digest(encoded(files))
            or manifest["prompt_sha256"] != digest((prompt + "\n").encode())
            or small_regular(host / "prompt.txt", 4096) != (prompt + "\n").encode()):
        raise ValueError("fixture, verifier or prompt differs from frozen manifest")
    if {p.name for p in work.iterdir() if p.name != ".git"} != set(files):
        return False
    for name, original in files.items():
        path = work / name
        mode = stat.S_IMODE(path.lstat().st_mode)
        if mode != 0o644 or (name != allowed
                              and small_regular(path, len(original.encode())) != original.encode()):
            return False
    if allowed is None:
        from receipt import reject_duplicate_keys

        return answer is not None and encoded(json.loads(
            small_regular(answer, ANSWER_LIMIT).decode("utf-8"),
            object_pairs_hook=reject_duplicate_keys,
        )) == encoded(expected)
    data = small_regular(work / allowed, 8192)
    with tempfile.TemporaryDirectory(prefix="delegist-verifier-") as temp:
        scratch = Path(temp)
        if task == "bug-fix":
            path = scratch / allowed
            path.write_bytes(data)
            return verify_bug(path, scratch)
        return verify_unit(data, scratch)


def self_test():
    with tempfile.TemporaryDirectory(prefix="delegist-cards-") as temp:
        for task, (_, _, allowed, expected) in CARDS.items():
            trial = Path(temp) / task
            manifest = prepare(task, trial)
            match = prepare(task, Path(temp) / (task + "-repeat"))
            if match != manifest:
                raise RuntimeError(f"{task}: initial repository is not reproducible")
            answer = trial / "host" / "answer.json" if allowed is None else None
            if answer:
                answer.write_bytes(b"{}")
            if verify(trial, answer):
                raise RuntimeError(f"{task}: negative control passed")
            if answer:
                answer.write_bytes(encoded(expected))
            else:
                (trial / "work" / allowed).write_text(expected)
            if not verify(trial, answer):
                raise RuntimeError(f"{task}: positive control failed")
            (trial / "work" / "out-of-scope").touch()
            if verify(trial, answer):
                raise RuntimeError(f"{task}: unauthorized file passed")
            print(json.dumps({"task": task, "negative": "rejected", "positive": "accepted",
                              "out_of_scope": "rejected", "manifest": manifest}))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("task", choices=CARDS)
    prep.add_argument("trial", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("trial", type=Path)
    check.add_argument("--answer", type=Path)
    commands.add_parser("self-test")
    args = p.parse_args()
    if args.action == "prepare":
        print(json.dumps(prepare(args.task, args.trial.absolute())))
    elif args.action == "verify":
        try:
            passed = verify(args.trial.absolute(), args.answer)
        except (OSError, ValueError, subprocess.TimeoutExpired, KeyError, TypeError, SyntaxError):
            passed = False
        print(json.dumps({"acceptance": "pass" if passed else "fail"}))
        raise SystemExit(0 if passed else 1)
    else:
        self_test()


if __name__ == "__main__":
    main()

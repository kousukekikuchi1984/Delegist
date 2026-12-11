"""Run the AEL v0.1.0 experiment without editing a tracked source or refreshing the lock."""
import argparse
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
CASES = [
    ("rename_rust_symbol", "src/main.rs", "fn outcome(", "fn experimental_outcome(",
     1, "bind/broken-anchor"),
    ("edit_bound_test", "src/main.rs", 'assert_eq!(serde_json::json!(status), expected_status, "{row}");',
     'assert_ne!(serde_json::json!(status), expected_status, "{row}");', 1, "drift/verifier-modified"),
    ("remove_bound_test_anchor", "src/main.rs", "fn classifier_matches_the_formal_outcome_vectors(",
     "fn renamed_outcome_vectors(", 1, "bind/missing-verifier"),
    ("forbidden_import", "src/events.rs", "use serde::{Deserialize, Deserializer};",
     "use crate::version::read;\nuse serde::{Deserialize, Deserializer};",
     1, "arch/forbidden-dep"),
    ("unapproved_spec_edit", ".ael/system.k", "Use the existing completeness predicate",
     "Use a changed completeness predicate", 3, "model/readonly-spec"),
    ("rename_lean_theorem", "formal/Delegist/Contract.lean", "theorem completed_iff",
     "theorem completed_changed", 1, "drift/verifier-modified"),
    ("rename_veil_property", "formal/Delegist/Lifecycle.lean", "safety [noFalseCompletion]",
     "safety [completionChanged]", 1, "drift/verifier-modified"),
    ("comment_only_lean_change", "formal/Delegist/Contract.lean", "theorem completed_iff",
     "-- Explain completion evidence.\ntheorem completed_iff", 1, "drift/verifier-modified"),
    ("equivalent_rust_edit", "src/events.rs", 'if frame.jsonrpc != "2.0" {',
     'if frame.jsonrpc.as_str() != "2.0" {', 0, None),
    ("false_completion", "src/main.rs",
     'Some(Stop::Cancelled) | None => (Status::Unknown, Some(ExecutionStateUnavailable)),',
     'Some(Stop::Cancelled) | None => (Status::Completed, None),', 0, None),
]


def run(cwd, *command, expected=0):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if result.returncode != expected:
        raise SystemExit(f"{command} returned {result.returncode}, expected {expected}\n"
                         f"{(result.stdout + result.stderr)[-5000:]}")
    return result


def ael(root, binary, *command, expected=0):
    return run(root, binary, "--no-daemon", *command, expected=expected)


def report(**values):
    print(json.dumps(values), flush=True)


def snapshot(directory):
    # Only this scratch Git history uses SHA-1. Archive the exact committed file contents.
    archive = directory / "source.tar"
    tree = directory / "checkout"
    tree.mkdir()
    run(ROOT, "git", "archive", "--format=tar", "-o", archive, "HEAD")
    with tarfile.open(archive) as source:
        source.extractall(tree, filter="data")
    run(tree, "git", "init", "-q", "--template=", "--object-format=sha1")
    run(tree, "git", "add", "--all")
    run(tree, "git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
        "-c", "user.name=Delegist experiment", "-c", "user.email=experiment@localhost",
        "commit", "-qm", "Snapshot Delegist for the AEL experiment")
    return tree


def check(tree, binary, name, exit_code=0, expected_rule=None):
    start = monotonic()
    result = ael(tree, binary, "check", "--strict", "--json", expected=exit_code)
    details = json.loads(result.stdout)
    rules = sorted({diagnostic["rule"] for diagnostic in details["diagnostics"]})
    if rules != ([expected_rule] if expected_rule else []):
        raise SystemExit(f"{name}: unexpected AEL findings {rules}")
    report(case=name, ael_exit=exit_code, rules=rules, seconds=round(monotonic() - start, 3),
           resolved_verifiers=details["resolved_verifiers"])


def cargo(tree, *args, expected=0):
    return run(tree, "cargo", "+1.90.0", "test", "--locked", "--all-features",
               *args, expected=expected)


def drift(tree, binary):
    check(tree, binary, "baseline")
    vector_test = ("--bin", "delegist", "classifier_matches_the_formal_outcome_vectors")
    start = monotonic()
    cargo(tree, *vector_test)
    report(case="baseline", rust="shared vectors pass", seconds=round(monotonic() - start, 3))

    for name, relative, before, after, expected, rule in CASES:
        path = tree / relative
        original = path.read_bytes()
        if original.count(before.encode()) != 1:
            raise SystemExit(f"{name}: mutation must identify one source location")
        path.write_bytes(original.replace(before.encode(), after.encode(), 1))
        try:
            check(tree, binary, name, expected, rule)
            if name == "unapproved_spec_edit":
                delta = ael(tree, binary, "diff", "--fail-on-breaking", "--json")
                entries = json.loads(delta.stdout)["contract_text_changes"]
                if [entry["key"]["id"] for entry in entries] != ["INV-004"]:
                    raise SystemExit("AEL diff did not surface the INV-004 edit")
                report(case=name, diff_exit=0, text_change="INV-004")
            elif name == "equivalent_rust_edit":
                cargo(tree, "--bin", "delegist", "events::tests")
                report(case=name, rust="event reader tests pass")
            elif name == "false_completion":
                result = cargo(tree, *vector_test, expected=101)
                if 'String("completed")' not in result.stdout or 'right: "unknown"' not in result.stdout:
                    raise SystemExit(f"Unexpected Rust failure\n{result.stdout[-3500:]}")
                report(case=name, rust="shared vectors reject false completion")
        finally:
            path.write_bytes(original)


def context(tree, binary):
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")
    baseline = [(tree / p).read_text() for p in (
        "CONTRIBUTING.md", "docs/architecture.md", "docs/formal-verification.md"
    )]
    system_map = ael(tree, binary, "map").stdout
    decision = ael(tree, binary, "inspect", "decision.foreground_execution").stdout
    tasks = [
        ("Change JSON-RPC envelope validation before accepting terminal evidence.", "src/events.rs"),
        ("Change receipt serialization while preserving the outcome after a report write failure.",
         "src/main.rs"),
    ]
    contract_source = (tree / "formal/Delegist/Contract.lean").read_text()
    lifecycle_source = (tree / "formal/Delegist/Lifecycle.lean").read_text()
    receipt_budget = contract_source[contract_source.index("theorem receipt_budget "):]
    receipt_budget = receipt_budget[:receipt_budget.index("  omega") + len("  omega")]
    completion_proof = contract_source[
        contract_source.index("theorem completed_iff "):contract_source.index("/-- JSON punctuation")
    ].strip()
    safety_clauses = lifecycle_source[
        lifecycle_source.index("safety [noFalseCompletion]"):lifecycle_source.index("-- INV-008")
    ].strip()

    for request, path in tasks:
        contract = ael(tree, binary, "contract", path).stdout
        from_ael = [system_map, contract, decision]
        formal = [completion_proof, safety_clauses] if path == "src/events.rs" else [
            receipt_budget + "\n\n" + completion_proof, safety_clauses,
        ]
        for arm, documents in (("A", baseline), ("B", from_ael), ("B+formal", from_ael + formal)):
            bundle = "\n\n".join(documents)
            report(request=request, file=path, arm=arm, bytes=len(bundle.encode()),
                   estimated_tokens=len(encoding.encode(bundle)), retrievals=len(documents))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ael", type=Path, required=True, help="Path to verified native AEL v0.1.0")
    parser.add_argument("--context", action="store_true", help="Measure retrieval bundles with tiktoken")
    args = parser.parse_args()
    binary = args.ael.resolve(strict=True)
    if ael(ROOT, binary, "--version").stdout.strip() != "ael 0.1.0":
        raise SystemExit("AEL v0.1.0 is required")
    git_format = run(ROOT, "git", "rev-parse", "--show-object-format").stdout.strip()
    if git_format == "sha256":
        direct = ael(ROOT, binary, "check", "--strict", expected=70)
        if 'Object format is not enabled' not in direct.stderr or 'sha256' not in direct.stderr:
            raise SystemExit(f"Unexpected native checkout failure: {direct.stderr.strip()}")
        report(case="native_checkout", git_format=git_format, ael_exit=70,
               error="Git object format is not enabled in this build")
    with tempfile.TemporaryDirectory(prefix="delegist-ael-") as tmp:
        tree = snapshot(Path(tmp))
        drift(tree, binary)
        if args.context:
            context(tree, binary)


if __name__ == "__main__":
    main()

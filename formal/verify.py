"""Run proof checks and require positive and negative finite-model results."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parent


def run(*command: str, succeeds: bool = True) -> str:
    # Lake initializes fresh checkouts for the pinned SHA-1 dependencies.
    env = dict(os.environ, GIT_DEFAULT_HASH="sha1")
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    output = result.stdout + result.stderr
    if (result.returncode == 0) != succeeds:
        raise SystemExit(output[-12000:])
    return output


def main() -> None:
    start = monotonic()
    lockfile = ROOT / "lake-manifest.json"
    locked = lockfile.read_bytes()
    output = run("lake", "build")
    if lockfile.read_bytes() != locked:
        raise SystemExit("Lake modified the locked dependency manifest")
    lifecycle = ROOT / "Delegist" / "Lifecycle.lean"
    for source in [*ROOT.glob("*.lean"), *lifecycle.parent.glob("*.lean")]:
        if re.search(r"\b(sorry|admit|axiom|native_decide)\b", source.read_text()):
            raise SystemExit(f"Proof bypass marker in {source.name}")

    print(run("lake", "env", "lean", "--run", "Vectors.lean").strip())
    if "Audited " not in output:
        output = run("lake", "lean", str(lifecycle.relative_to(ROOT)))
    result = re.search(r"No violation \(explored ([1-9][0-9]*) states\)", output)
    witnesses = output.count("Satisfying trace found")
    proofs = re.search(r"Audited ([1-9][0-9]*) Lean induction proofs", output)
    if result is None or proofs is None or witnesses != 5:
        raise SystemExit(output[-12000:])

    original = lifecycle.read_text()
    # The mutation should fail its safety check independently of trace queries.
    original = original[:original.index("sat trace [initialState]")] + "end Execution\n"
    guard = "  require attempts = zero\n"
    if original.count(guard) != 1:
        raise SystemExit("Retry mutation no longer identifies a unique guard")
    with tempfile.TemporaryDirectory(dir=ROOT / ".lake") as directory:
        mutant = Path(directory) / "Mutant.lean"
        mutant.write_text(original.replace(guard, "  require attempts = zero ∨ ¬ streamValid\n", 1))
        output = run("lake", "lean", str(mutant.relative_to(ROOT)), succeeds=False)
        if not re.search(r"Violation: safety_failure \(violates: singleTurn\)", output):
            raise SystemExit(output[-12000:])
        print(output[-5000:].strip())

    print(json.dumps({"reachable_states": int(result[1]), "reachable_witnesses": witnesses,
                      "induction_proofs": int(proofs[1]),
                      "retry_mutant": "rejected",
                      "verification_seconds": round(monotonic() - start, 2)}))


if __name__ == "__main__":
    main()

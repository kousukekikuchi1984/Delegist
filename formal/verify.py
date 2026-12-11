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
    if result is None or proofs is None or witnesses != 12:
        raise SystemExit(output[-12000:])

    # Check that plausible faults produce the expected safety violations.
    original = lifecycle.read_text().split("sat trace [initialState]", 1)[0] + "end Execution\n"
    mutations = (
        ("RetryAfterFailure", "  require streamValid ∧ attempts = zero\n",
         "  require (streamValid ∧ attempts = zero) ∨ ¬ streamValid\n", "singleTurn"),
        ("PromptBeforeSession", "  require protocol = sessionReady\n",
         "", "promptRequiresSession"),
        ("ExitFiveAsDenial", "  else if permissionRefused then\n",
         "  else if permissionRefused ∨ processExit = exitFive then\n",
         "postLaunchFailureHasEvidence"),
    )
    with tempfile.TemporaryDirectory(dir=ROOT / ".lake") as directory:
        for name, original_line, replacement, invariant in mutations:
            if original.count(original_line) != 1:
                raise SystemExit(f"{name} mutation does not identify a unique line")
            mutant = Path(directory) / f"{name}.lean"
            mutant.write_text(original.replace(original_line, replacement, 1))
            output = run("lake", "lean", str(mutant.relative_to(ROOT)), succeeds=False)
            violation = f"Violation: safety_failure (violates: {invariant})"
            if violation not in output:
                raise SystemExit(output[-12000:])
            print(f"{name}: {violation}")

    print(json.dumps({"reachable_states": int(result[1]), "reachable_witnesses": witnesses,
                      "induction_proofs": int(proofs[1]),
                      "rejected_mutations": [name for name, *_ in mutations],
                      "verification_seconds": round(monotonic() - start, 2)}))



if __name__ == "__main__":
    main()

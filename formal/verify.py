"""Run proof checks and require positive and negative finite-model results."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from time import monotonic, process_time

ROOT = Path(__file__).resolve().parent


def run(*command: str, succeeds: bool = True) -> tuple[str, float]:
    # Lake initializes fresh checkouts for the pinned SHA-1 dependencies.
    env = dict(os.environ, GIT_DEFAULT_HASH="sha1")
    start = monotonic()
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    elapsed = monotonic() - start
    output = result.stdout + result.stderr
    if (result.returncode == 0) != succeeds:
        errors = "\n".join(line for line in output.splitlines()
                           if line.startswith(("error:", "fatal:", "✖")))
        raise SystemExit(errors[-8000:] + "\n" + output[-12000:])
    return output, elapsed


def measured(stage: str, *command: str) -> tuple[str, float]:
    output, elapsed = run(*command)
    print(json.dumps({"stage": stage, "seconds": round(elapsed, 3)}), flush=True)
    return output, elapsed


def check_dependency_sources(manifest: bytes, *, require_all: bool) -> None:
    for package in json.loads(manifest)["packages"]:
        checkout = ROOT / ".lake" / "packages" / package["name"]
        if not require_all and not checkout.exists():
            continue
        command = ("git", "-C", str(checkout))
        revision, _ = run(*command, "rev-parse", "HEAD")
        if package["type"] != "git" or revision.strip() != package["rev"]:
            raise SystemExit(f"Unexpected Lake dependency revision in {checkout.name}")
        changes, _ = run(*command, "diff", "--name-only", "HEAD", "--")
        if changes:
            raise SystemExit(f"Modified Lake dependency checkout {checkout.name}: {changes.strip()}")


def proof_timings(output: str) -> dict[str, float]:
    markers = dict(re.findall(r"Delegist timing (\w+) (\d+)", output))
    points = ("model_start", "model_end", "induction_start", "audit_start", "audit_end")
    stamps = [int(markers.get(point, "-1")) for point in points]
    if stamps[0] < 0 or stamps != sorted(stamps):
        raise SystemExit("Missing or unordered Lean profiling markers")
    stages = ("veil_model_check", "symbolic_witnesses", "induction_proof_compilation",
              "induction_proof_audit")
    return {stage: (b - a) / 1000 for stage, a, b in zip(stages, stamps, stamps[1:])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutation-jobs", type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    start = monotonic()
    python_start = process_time()
    lockfile = ROOT / "lake-manifest.json"
    locked = lockfile.read_bytes()
    lifecycle = ROOT / "Delegist" / "Lifecycle.lean"
    for source in [*ROOT.glob("*.lean"), *lifecycle.parent.glob("*.lean")]:
        if re.search(r"\b(sorry|admit|axiom|native_decide)\b", source.read_text()):
            raise SystemExit(f"Proof bypass marker in {source.name}")

    check_dependency_sources(locked, require_all=False)
    _, retrieve = measured("lake_dependency_retrieval_and_config", "lake", "env", "true")
    if lockfile.read_bytes() != locked:
        raise SystemExit("Lake modified the locked dependency manifest")
    check_dependency_sources(locked, require_all=True)
    # cvc5's package target runs its native preparation before the Veil import build.
    _, cvc5 = measured("cvc5_dependency_build", "lake", "build", "@cvc5")
    _, dependencies = measured("veil_dependency_build", "lake", "build", "+Veil")
    output, project = measured("project_build", "lake", "build")
    if lockfile.read_bytes() != locked:
        raise SystemExit("Lake modified the locked dependency manifest")

    vector_output, vectors = measured("shared_vectors", "lake", "env", "lean", "--run", "Vectors.lean")
    print(vector_output.strip())
    replay = 0.0
    if "Audited " not in output:
        output, replay = run("lake", "lean", str(lifecycle.relative_to(ROOT)))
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

    def verify_mutant(case):
        name, original_line, replacement, invariant = case
        if original.count(original_line) != 1:
            raise SystemExit(f"{name} mutation does not identify a unique line")
        mutant = Path(directory) / f"{name}.lean"
        mutant.write_text(original.replace(original_line, replacement, 1))
        output, elapsed = run("lake", "lean", str(mutant.relative_to(ROOT)), succeeds=False)
        violation = f"Violation: safety_failure (violates: {invariant})"
        if violation not in output:
            raise SystemExit(output[-12000:])
        return name, violation, elapsed

    mutation_start = monotonic()
    with tempfile.TemporaryDirectory(dir=ROOT / ".lake") as directory:
        with ThreadPoolExecutor(max_workers=args.mutation_jobs) as pool:
            rejected = list(pool.map(verify_mutant, mutations))
    mutation_wall = monotonic() - mutation_start
    for name, violation, _ in rejected:
        print(f"{name}: {violation}")

    elapsed = monotonic() - start
    if lockfile.read_bytes() != locked:
        raise SystemExit("Lake modified the locked dependency manifest")
    lean_stages = proof_timings(output)
    profile = {
        "lake_dependency_retrieval_and_config": retrieve,
        "cvc5_dependency_build": cvc5,
        "veil_dependency_build": dependencies,
        "project_build_including_proof_phases": project,
        "shared_vectors": vectors,
        "positive_replay": replay,
        "other_project_compilation": max(0.0, (replay or project) - sum(lean_stages.values())),
        **lean_stages,
        "mutation_batch_wall": mutation_wall,
        "python_cpu": process_time() - python_start,
        "driver_wall_outside_subprocesses_and_mutation_batch": (
            elapsed - retrieve - cvc5 - dependencies - project - vectors - replay - mutation_wall
        ),
    }
    print(json.dumps({
        "reachable_states": int(result[1]),
        "reachable_witnesses": witnesses,
        "induction_proofs": int(proofs[1]),
        "rejected_mutations": [name for name, _, _ in rejected],
        "verification_seconds": round(elapsed, 3),
        "stage_seconds": {stage: round(value, 3) for stage, value in profile.items()},
        "mutation_seconds": {name: round(value, 3) for name, _, value in rejected},
        "mutation_jobs": args.mutation_jobs,
    }))


if __name__ == "__main__":
    main()

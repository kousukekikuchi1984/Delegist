"""Run proof checks and require positive and negative finite-model results."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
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


def verify_mutations(lifecycle: Path, jobs: int):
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
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rejected = list(pool.map(verify_mutant, mutations))
    mutation_wall = monotonic() - mutation_start
    for name, violation, _ in rejected:
        print(f"{name}: {violation}")

    return rejected, mutation_wall


def model_evidence(output: str) -> tuple[int, int]:
    result = re.search(r"No violation \(explored ([1-9][0-9]*) states\)", output)
    witnesses = output.count("Satisfying trace found")
    if result is None or witnesses != 12:
        raise SystemExit(output[-12000:])
    return int(result[1]), witnesses


def proof_inventory(output: str) -> dict[str, list[str]]:
    lines = re.findall(r"Delegist replay inventory (\[.*\])$", output, re.MULTILINE)
    if len(lines) != 1:
        raise SystemExit("Expected one proof inventory")
    return normalize_inventory(json.loads(lines[0]))


def normalize_inventory(records) -> dict[str, list[str]]:
    proofs = {name: sorted(dependencies) for name, dependencies in records}
    if not proofs or len(proofs) != len(records):
        raise SystemExit("Empty or duplicate induction proof inventory")
    return proofs


def profile_lifecycle_behavior(path: Path, source: str, expected: tuple[int, int], setup: Path):
    def mark(name):
        return ('\n#eval show IO Unit from do IO.println '
                f's!"Delegist timing {name} {{← IO.monoMsNow}}"\n')

    for anchor, name in (("\nset_option veil.smt.trust", "behavior_entered"),
                         ("\n#gen_spec", "behavior_spec_start")):
        if source.count(anchor) != 1:
            raise SystemExit(f"Expected one profiling anchor: {anchor}")
        source = source.replace(anchor, mark(name) + anchor, 1)
    source += """
open Lean in
run_cmd do
  let results ← Veil.Verifier.waitFilteredSync Veil.VCMetadata.isTrace
  let report := results.vcs.map fun vc => (vc.name, vc.timing.successfulDischargerTime)
  IO.println s!"Delegist timing behavior_traces_done {← IO.monoMsNow}"
  IO.println s!"Delegist trace times {(toJson report).compress}"

end Execution
"""
    relative = str(path.relative_to(ROOT))
    build = json.loads(setup.read_text())
    if build.get("name") != "Delegist.Lifecycle" or not build.get("plugins"):
        raise SystemExit("Unexpected Lifecycle setup")
    build["name"] = "_unknown"
    build.pop("package", None)
    external_setup = path.with_suffix(".setup.json")
    external_setup.write_text(json.dumps(build))
    commands = (
        ("lake", ("lake", "lean", relative)),
        ("prepared", ("lake", "env", "lean", f"--setup={external_setup}", relative)),
        ("two_workers", ("lake", "lean", relative, "--", "--threads=2")),
        ("solver_default", ("lake", "lean", relative)),
    )
    elapsed = 0.0
    trace_names = None
    for label, command in commands:
        trial = source
        if label == "solver_default":
            trial = trial.replace("\nsat trace [initialState]", "\nset_option veil.smt.finiteModelFind false\n\nsat trace [initialState]", 1)
        path.write_text(trial)
        start = monotonic()
        output, wall = run(*command)
        if model_evidence(output) != expected:
            raise SystemExit("Behavior variant changed finite model or witness coverage")
        count = re.findall(r"Delegist trace times (\[.*\])$", output, re.MULTILINE)
        if len(count) != 1:
            raise SystemExit("Missing symbolic witness timing")
        traces = dict(json.loads(count[0]))
        names = sorted(traces)
        if len(names) != expected[1] or any(t is None for t in traces.values()):
            raise SystemExit("Symbolic witness did not complete with a success timing")
        if trace_names is not None and names != trace_names:
            raise SystemExit("Symbolic witness names changed")
        trace_names = names
        times = dict(re.findall(r"Delegist timing (\w+) (\d+)", output))
        points = ("behavior_entered", "behavior_spec_start", "model_start", "model_end",
                  "induction_start", "behavior_traces_done")
        stamps = [int(times[point]) for point in points]
        if stamps != sorted(stamps):
            raise SystemExit("Unordered behavior timing markers")
        stage_names = ("elaborate_model", "generate_veil_spec", "finite_model_check",
                       "queue_witnesses", "await_witnesses")
        phases = {name: (b - a) / 1000 for name, a, b in zip(stage_names, stamps, stamps[1:])}
        print(json.dumps({"behavior_variant": label, "wall_seconds": round(wall, 3),
                          "outside_markers_seconds": round(wall - sum(phases.values()), 3),
                          "phases_seconds": phases, "witness_milliseconds": traces}), flush=True)
        elapsed += monotonic() - start
    return elapsed


def compare_lifecycle_replay(lifecycle, locked, output, states, witnesses, proof_count,
                             full_mutations, jobs, full_wall):
    # This experiment reuses only artifacts freshly built in this invocation.
    # Never accept an external project artifact or reuse a cached success verdict.
    start = monotonic()
    original = lifecycle.read_bytes()
    library = ROOT / ".lake" / "build" / "lib" / "lean" / "Delegist"
    artifacts = [library / f"Lifecycle.olean{suffix}" for suffix in ("", ".server", ".private")]
    if not all(path.is_file() for path in artifacts):
        raise SystemExit("Missing Lifecycle module artifacts, including private declarations")
    fingerprints = [sha256(path.read_bytes()).digest() for path in artifacts]
    expected = proof_inventory(output)
    if len(expected) != proof_count:
        raise SystemExit("Induction proof inventory differs from the full audit count")

    check_dependency_sources(locked, require_all=True)
    replay_output, kernel = measured("lifecycle_kernel_replay", "lake", "env", "leanchecker",
                                     "--verbose", "Delegist.Lifecycle")
    if "replaying Delegist.Lifecycle" not in replay_output.splitlines():
        raise SystemExit("Lean kernel replay did not report the Lifecycle module")

    # Verify the imported private declarations and their axioms against the full
    # audit. The finite model, witnesses, and negative controls run independently.
    with tempfile.TemporaryDirectory(dir=ROOT / ".lake") as directory:
        trial = Path(directory)
        audit = trial / "ReplayAudit.lean"
        inventory_file = trial / "replay-inventory.json"
        inventory_path = json.dumps(str(inventory_file.relative_to(ROOT)))
        names = json.dumps(json.dumps(list(expected)))
        audit.write_text(f"""module
import all Delegist.Lifecycle

open Lean in
run_cmd do
  let .ok names := (Json.parse {names}).bind (fromJson? (α := Array Name))
    | throwError "Invalid replay proof inventory"
  let mut inventory := #[]
  for name in names do
    unless (← getEnv).contains name do
      throwError "Missing replay induction proof {{name}}"
    let dependencies ← collectAxioms name
    inventory := inventory.push (name, dependencies)
  IO.FS.writeFile {inventory_path} (toJson inventory).compress
""")
        _, audit_time = measured("lifecycle_replay_audit", "lake", "env", "lean",
                                 str(audit.relative_to(ROOT)))
        if not inventory_file.is_file():
            raise SystemExit("Kernel replay audit did not produce a proof inventory")
        if normalize_inventory(json.loads(inventory_file.read_text())) != expected:
            raise SystemExit("Proof names or axiom dependencies differ after kernel replay")

        boundary = "\n#check_invariants\n"
        source = original.decode()
        if source.count(boundary) != 1:
            raise SystemExit("Expected one boundary before induction proof generation")
        behavior = trial / "ReplayBehavior.lean"
        behavior.write_text(source.split(boundary, 1)[0] + "\nend Execution\n")
        # Lake loads the cvc5 native plugin needed by the symbolic witnesses.
        behavior_output, behavior_time = measured("lifecycle_replay_behavior", "lake", "lean",
                                                  str(behavior.relative_to(ROOT)))
        if model_evidence(behavior_output) != (states, witnesses):
            raise SystemExit("Finite model or witness coverage differs after kernel replay")
        profiling = profile_lifecycle_behavior(
            trial / "ProfileBehavior.lean", source.split(boundary, 1)[0], (states, witnesses),
            ROOT / ".lake/build/ir/Delegist/Lifecycle.setup.json")

    _, contract = measured("replay_contract", "lake", "lean", "Delegist/Contract.lean")
    _, imports = measured("replay_project_imports", "lake", "lean", "Delegist.lean")
    vector_output, vectors = measured("replay_shared_vectors", "lake", "env", "lean",
                                      "--run", "Vectors.lean")
    print(vector_output.strip())
    mutations, mutation_wall = verify_mutations(lifecycle, jobs)
    if [(name, violation) for name, violation, _ in mutations] != [
        (name, violation) for name, violation, _ in full_mutations
    ]:
        raise SystemExit("Mutation evidence differs after kernel replay")
    if lifecycle.read_bytes() != original or (ROOT / "lake-manifest.json").read_bytes() != locked:
        raise SystemExit("Formal inputs changed during kernel replay")
    if [sha256(path.read_bytes()).digest() for path in artifacts] != fingerprints:
        raise SystemExit("Lifecycle artifacts changed during kernel replay")

    print(json.dumps({
        "comparison": "fresh_project_proof_build_vs_same_runner_kernel_replay",
        "full_project_path_seconds": round(full_wall, 3),
        "replay_project_path_seconds": round(monotonic() - start - profiling, 3),
        "lifecycle_artifact_bytes": sum(path.stat().st_size for path in artifacts),
        "kernel_replay_seconds": round(kernel, 3),
        "audit_seconds": round(audit_time, 3),
        "model_and_witnesses_seconds": round(behavior_time, 3),
        "contract_seconds": round(contract, 3),
        "project_imports_seconds": round(imports, 3),
        "shared_vectors_seconds": round(vectors, 3),
        "mutation_batch_seconds": round(mutation_wall, 3),
        "verified_proof_names_and_axioms": len(expected),
        "reachable_states": states,
        "reachable_witnesses": witnesses,
        "rejected_mutations": [name for name, _, _ in mutations],
    }), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutation-jobs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--compare-lifecycle-replay", action="store_true")
    args = parser.parse_args()
    if args.compare_lifecycle_replay:
        if (ROOT / ".lake" / "build").exists():
            raise SystemExit("Move the project build directory aside before comparing fresh proof generation")
        os.environ["DELEGIST_REPLAY_COMPARISON"] = "1"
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
    project_start = monotonic()
    output, project = measured("project_build", "lake", "build")
    if lockfile.read_bytes() != locked:
        raise SystemExit("Lake modified the locked dependency manifest")

    vector_output, vectors = measured("shared_vectors", "lake", "env", "lean", "--run", "Vectors.lean")
    print(vector_output.strip())
    replay = 0.0
    if "Audited " not in output:
        output, replay = run("lake", "lean", str(lifecycle.relative_to(ROOT)))
    states, witnesses = model_evidence(output)
    proofs = re.search(r"Audited ([1-9][0-9]*) Lean induction proofs", output)
    if proofs is None:
        raise SystemExit(output[-12000:])

    rejected, mutation_wall = verify_mutations(lifecycle, args.mutation_jobs)

    elapsed = monotonic() - start
    project_path_wall = monotonic() - project_start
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
        "reachable_states": states,
        "reachable_witnesses": witnesses,
        "induction_proofs": int(proofs[1]),
        "rejected_mutations": [name for name, _, _ in rejected],
        "verification_seconds": round(elapsed, 3),
        "stage_seconds": {stage: round(value, 3) for stage, value in profile.items()},
        "mutation_seconds": {name: round(value, 3) for name, _, value in rejected},
        "mutation_jobs": args.mutation_jobs,
    }))

    if args.compare_lifecycle_replay:
        compare_lifecycle_replay(lifecycle, locked, output, states, witnesses,
                                 int(proofs[1]), rejected, args.mutation_jobs, project_path_wall)


if __name__ == "__main__":
    main()

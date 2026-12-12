"""Validate version 1 trial JSONL and aggregate comparable B/C pairs."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from statistics import median
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples"))
from orchestrator import reject_duplicate_keys

TOKENS = ("input", "cached_input", "output")
MEASURES = ("execution_ms", "reconciliation_ms", "host_calls", "worker_turns",
            "tool_calls", "tool_result_bytes", "diagnostic_reads", "human_interventions")
PROVENANCE = ("fixture_commit", "prompt_sha256", "fixture_sha256", "verifier_sha256",
              "delegist", "acpx", "adapter", "node", "skill_sha256", "platform",
              "provider", "host_model", "worker_model", "policy", "configuration", "cache_state")
MATCH = ("fixture_commit", "prompt_sha256", "fixture_sha256", "verifier_sha256",
         "adapter", "delegist", "acpx", "node", "platform", "provider", "host_model", "worker_model",
         "policy", "configuration", "cache_state")
FIELDS = (
    "schema_version", "trial_id", "pair_id", "group", "task", "execution", "error",
    "dispatch_exit_code", "receipt_valid", "receipt_bytes", "acceptance", "retry_decision",
    "backend_version_rejected", "equivalent", "limitations", "provenance", "host_usage",
    "worker_usage", "text_token_estimate", *MEASURES,
)


def check(condition, label):
    if not condition:
        raise ValueError(label)


def keys(value, expected, label):
    check(isinstance(value, dict) and set(value) == set(expected), label)


def string(value):
    return isinstance(value, str) and bool(value.strip())


def nullable(value, predicate):
    return value is None or predicate(value)


def nonnegative(value):
    return type(value) is int and value >= 0


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def usage(obj, label):
    keys(obj, (*TOKENS, "source"), label)
    counts = [obj[k] for k in TOKENS]
    check(all(nullable(n, nonnegative) for n in counts)
          and nullable(obj["source"], string), label)
    check(not any(n is not None for n in counts) or string(obj["source"]), label + " source")
    i, cached, _ = counts
    check(i is None or cached is None or cached <= i, label + " cached subset")


def validate(row):
    keys(row, FIELDS, "record fields")
    check(type(row["schema_version"]) is int and row["schema_version"] == 1,
          "unsupported schema version")
    check(string(row["trial_id"]) and string(row["task"]) and nullable(row["pair_id"], string),
          "identity")
    check(row["group"] in ("B", "C") and row["execution"] in (
        None, "completed", "failed", "unknown", "unsupported", "incomplete"
    ), "group or execution")
    check(row["acceptance"] in (None, "pass", "fail", "withheld"), "acceptance")
    check(row["retry_decision"] in (None, "no-retry", "reconcile", "operator-authorized-separate-trial"),
          "retry decision")
    for k in MEASURES + ("receipt_bytes",):
        check(nullable(row[k], nonnegative), k)
    check(nullable(row["dispatch_exit_code"], lambda n: type(n) is int)
          and nullable(row["error"], string), "dispatch")
    for k in ("receipt_valid", "equivalent", "backend_version_rejected"):
        check(nullable(row[k], lambda x: type(x) is bool), k)
    if row["group"] == "B":
        check(row["receipt_valid"] is None and row["receipt_bytes"] is None,
              "acpx quiet output has no Delegist receipt")
    if row["receipt_valid"] is True:
        check(type(row["receipt_bytes"]) is int and 1 <= row["receipt_bytes"] <= 384
              and (row["dispatch_exit_code"], row["execution"]) in
              ((0, "completed"), (1, "failed"), (2, "unknown")), "valid receipt")
    check(isinstance(row["limitations"], list) and all(map(string, row["limitations"])),
          "limitations")
    keys(row["provenance"], PROVENANCE, "provenance")
    for k, value in row["provenance"].items():
        check(nullable(value, digest if k.endswith("sha256") or k == "fixture_commit" else string), k)
    if row["equivalent"] is True:
        check(row["pair_id"] is not None and all(row["provenance"][k] is not None for k in MATCH),
              "equivalent trial lacks matched provenance")
    usage(row["host_usage"], "host usage")
    usage(row["worker_usage"], "worker usage")
    estimate = row["text_token_estimate"]
    if estimate is not None:
        keys(estimate, ("tokens", "method"), "text token estimate")
        check(nonnegative(estimate["tokens"]) and string(estimate["method"]), "text token estimate")
    return row


def empty(trial, pair, group, task):
    row = dict.fromkeys(FIELDS)
    row.update(schema_version=1, trial_id=trial, pair_id=pair, group=group,
               task=task, limitations=[], provenance=dict.fromkeys(PROVENANCE),
               host_usage=dict.fromkeys((*TOKENS, "source")), worker_usage=dict.fromkeys((*TOKENS, "source")))
    return row


def load(paths):
    seen = set()
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    row = validate(json.loads(line, object_pairs_hook=reject_duplicate_keys))
                    check(row["trial_id"] not in seen, "duplicate trial_id")
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"{path}:{line_no}: {exc}") from exc
                seen.add(row["trial_id"])
                yield row


def distribution(values):
    return {"n": len(values), "median": median(values) if values else None,
            "min": min(values) if values else None, "max": max(values) if values else None}


def aggregate(rows):
    groups = defaultdict(list)
    pairs = defaultdict(list)
    for row in rows:
        groups[row["group"]].append(row)
        if row["pair_id"] is not None:
            pairs[row["task"], row["pair_id"]].append(row)
    summary = {}
    for name, group in sorted(groups.items()):
        summary[name] = {
            "trials": len(group),
            "execution": Counter(row["execution"] or "unreported" for row in group),
            "acceptance": Counter(row["acceptance"] or "unreported" for row in group),
            "backend_version_rejections": sum(row["backend_version_rejected"] is True for row in group),
            "receipt_validity": Counter(
                "unreported" if row["receipt_valid"] is None else str(row["receipt_valid"]).lower()
                for row in group
            ),
            "receipt_bytes": distribution([r["receipt_bytes"] for r in group if r["receipt_bytes"] is not None]),
            "measures": {k: distribution([r[k] for r in group if r[k] is not None]) for k in MEASURES},
            "actual_usage": {side: {k: distribution([r[side][k] for r in group if r[side][k] is not None])
                                    for k in TOKENS} for side in ("host_usage", "worker_usage")},
        }
    differences = defaultdict(lambda: defaultdict(list))
    matched = Counter()
    dispositions = Counter()
    for (task, _), trials in pairs.items():
        by_arm = {r["group"]: r for r in trials}
        if set(by_arm) != {"B", "C"} or len(trials) != 2:
            dispositions["unpaired-or-ambiguous"] += 1
            continue
        b, c = by_arm["B"], by_arm["C"]
        if not all(r["equivalent"] is True for r in trials) or any(
            b["provenance"][k] != c["provenance"][k] for k in MATCH
        ):
            dispositions["non-equivalent"] += 1
            continue
        dispositions["matched"] += 1
        matched[task] += 1
        for side in ("host_usage", "worker_usage"):
            for k in TOKENS:
                if all(r[side][k] is not None for r in trials) and b[side]["source"] == c[side]["source"]:
                    differences[task][f"{side}.{k}"].append(c[side][k] - b[side][k])
        for k in MEASURES:
            if all(r[k] is not None for r in trials):
                differences[task][k].append(c[k] - b[k])
    return {"groups": summary, "pair_dispositions": dispositions,
            "trials_without_pair_id": sum(r["pair_id"] is None for g in groups.values() for r in g),
            "matched_pairs_c_minus_b": {
                task: {"pairs": total, "metrics": {metric: distribution(values)
                        for metric, values in differences[task].items()}}
                for task, total in sorted(matched.items())
            }}


def self_test():
    b, c, failed, missing = [empty(*args) for args in (
        ("b", "match", "B", "bug-fix"), ("c", "match", "C", "bug-fix"),
        ("failed", "unmatched", "C", "review"), ("missing", None, "C", "review"),
    )]
    for row in (b, c):
        row["provenance"].update({k: "a" * 64 if k.endswith("sha256") or k == "fixture_commit" else "same"
                                  for k in MATCH})
        row.update(equivalent=True, execution="completed", acceptance="pass")
    b["host_usage"].update(input=100, cached_input=20, output=30, source="synthetic")
    c["host_usage"].update(input=70, cached_input=10, output=20, source="synthetic")
    c.update(receipt_bytes=103, receipt_valid=True, dispatch_exit_code=0)
    failed.update(execution="failed", acceptance="withheld", backend_version_rejected=True,
                  dispatch_exit_code=1, receipt_valid=True, receipt_bytes=50)
    missing.update(execution="incomplete", receipt_valid=False, retry_decision="reconcile")
    missing["text_token_estimate"] = {"tokens": 5, "method": "synthetic estimate"}
    validate(missing)
    with tempfile.TemporaryDirectory(prefix="delegist-jsonl-") as temp:
        path = Path(temp) / "synthetic.jsonl"
        records = "".join(json.dumps(row) + "\n" for row in (b, c, failed, missing))
        path.write_text(records)
        report = aggregate(load([path]))
        path.write_text(records + json.dumps(c) + "\n")
        try:
            list(load([path]))
        except ValueError as exc:
            check("duplicate trial_id" in str(exc), "unexpected duplicate diagnostic")
        else:
            raise ValueError("duplicate trial identity was accepted")
    check(report["groups"]["C"]["trials"] == 3 and report["groups"]["C"]["actual_usage"]["host_usage"]["input"]["n"] == 1,
          "dropped trial or treated missing/estimated usage as actual")
    check(report["groups"]["C"]["execution"] == {"completed": 1, "failed": 1, "incomplete": 1},
          "lost failed or incomplete trials")
    check(report["matched_pairs_c_minus_b"]["bug-fix"]["metrics"]["host_usage.input"]["median"] == -30,
          "incorrect pair delta")
    check(report["pair_dispositions"] == {"matched": 1, "unpaired-or-ambiguous": 1}, "lost unmatched pair")
    for invalid in (
        {**c, "schema_version": True}, {**c, "receipt_bytes": 385},
        {**c, "host_usage": {**c["host_usage"], "source": None}},
        {**c, "host_usage": {**c["host_usage"], "cached_input": 71}},
    ):
        try:
            validate(invalid)
        except ValueError:
            continue
        raise ValueError("invalid control was accepted")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    for name in ("validate", "aggregate"):
        command = commands.add_parser(name)
        command.add_argument("jsonl", nargs="+", type=Path)
    template = commands.add_parser("template")
    template.add_argument("--trial-id", required=True)
    template.add_argument("--pair-id")
    template.add_argument("--group", choices=("B", "C"), required=True)
    template.add_argument("--task", required=True)
    template.add_argument("--plan", type=Path)
    commands.add_parser("self-test")
    args = p.parse_args()
    try:
        if args.command == "self-test":
            output = self_test()
        elif args.command == "template":
            output = empty(args.trial_id, args.pair_id, args.group, args.task)
            if args.plan:
                plan = json.loads(args.plan.read_text(), object_pairs_hook=reject_duplicate_keys)
                check((plan["group"], plan["task"], plan["trial_id"]) ==
                      (args.group, args.task, args.trial_id), "plan identity")
                output["provenance"].update(plan["provenance"])
            validate(output)
        else:
            rows = list(load(args.jsonl))
            output = {"valid_trials": len(rows)} if args.command == "validate" else aggregate(rows)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(2, f"measurement error: {exc}\n")
    print(json.dumps(output, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()

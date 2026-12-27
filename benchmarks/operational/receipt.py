"""Inspect a saved Delegist receipt or explicitly extract one bounded answer."""

import argparse
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples"))
from orchestrator import parse_receipt, read_report, reject_duplicate_keys, selection_metadata, usage_metadata


def read_prefix(path, bound):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("expected captured regular file")
        return stream.read(bound), info.st_size


def inspect(path, code):
    raw, size = read_prefix(path, 385)
    try:
        receipt, ident = parse_receipt(raw, code)
    except (KeyError, TypeError, ValueError):
        return {"receipt_valid": False, "receipt_bytes": size or None,
                "status": "unknown", "error": "UNREADABLE_RECEIPT"}, None
    result = {"receipt_valid": True, "receipt_bytes": size,
              "status": receipt["status"], "error": receipt.get("error")}
    return result, ident if receipt.get("report") else None


def extract(root, ident, answer):
    folder = root / ident
    if root.is_symlink() or folder.is_symlink():
        raise ValueError("symlink in report path")
    data, size = read_prefix(folder / "report.json", 8193)
    if size > 8192:
        raise ValueError("oversized report")
    report = json.loads(data.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
    content = report["untrusted_text_prefix"]
    if (report["version"] != 2 or report["status"] != "completed"
            or report["text_truncated"] is not False or not isinstance(content, str)
            or len(content.encode("utf-8")) > 1024):
        raise ValueError("complete bounded answer unavailable")
    fd = os.open(answer, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content.encode("utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt", type=Path)
    p.add_argument("exit_code", type=int)
    p.add_argument("--report-root", type=Path)
    p.add_argument("--answer-out", type=Path)
    p.add_argument("--usage", action="store_true", help="Read bounded worker usage explicitly")
    p.add_argument("--model-selection", action="store_true", help="Read bounded model evidence explicitly")
    a = p.parse_args()
    if bool(a.answer_out or a.usage or a.model_selection) != bool(a.report_root):
        p.error("use --report-root with --usage, --model-selection or --answer-out")
    try:
        result, ident = inspect(a.receipt, a.exit_code)
    except (OSError, ValueError) as exc:
        p.exit(2, f"receipt capture: {exc}\n")
    status = 0 if result["receipt_valid"] else 2
    report = None
    if ident and (a.usage or a.model_selection):
        try:
            report = read_report(a.report_root, ident, usage=True)
        except (OSError, ValueError):
            pass  # Each requested projection reports its own error below.
    for enabled, field, error, project in (
        (a.usage, "worker_usage", "usage_error", usage_metadata),
        (a.model_selection, "model_selection", "model_selection_error", selection_metadata),
    ):
        if enabled:
            result[field] = None
            if ident:
                try:
                    if report is None:
                        raise ValueError
                    result[field] = project(report, status=result["status"])
                except (KeyError, TypeError, ValueError):
                    result[error] = "UNREADABLE_REPORT"
                    status = 2
    if a.answer_out:
        try:
            if not ident or result["status"] != "completed":
                raise ValueError
            extract(a.report_root, ident, a.answer_out)
            result["answer_extracted"] = True
        except (OSError, ValueError, KeyError, TypeError):
            result["answer_extracted"] = False
            status = 2
    print(json.dumps(result, separators=(",", ":")))
    raise SystemExit(status)


if __name__ == "__main__":
    main()

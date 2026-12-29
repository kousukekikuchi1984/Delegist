"""Read selected github.com workflow runs in a local supervisor."""

import json
import os
import re
import subprocess
import time

from orchestrator import reject_duplicate_keys

FIELDS = "databaseId,url,headSha,status,conclusion,attempt"
POLL_SECONDS = 15
DEADLINE_SECONDS = 3600


def validate_ci(repo, sha, run_ids):
    if (not isinstance(repo, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", repo)
            or repo.split("/")[1] in (".", "..")):
        raise ValueError("expected owner/repository")
    if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", sha):
        raise ValueError("expected full commit SHA")
    if (not isinstance(run_ids, list) or not 1 <= len(run_ids) <= 16
            or any(type(i) is not int or not 1 <= i < 2**63 for i in run_ids)
            or len(set(run_ids)) != len(run_ids)):
        raise ValueError("expected 1 to 16 distinct positive run IDs")


def _view(gh, repo, sha, run_id, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    output = subprocess.check_output(
        [gh, "run", "view", str(run_id), "--repo", f"github.com/{repo}", "--json", FIELDS],
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=min(30, remaining),
        env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1"),
    )
    if len(output) > 4096:
        raise ValueError
    row = json.loads(output.decode(), object_pairs_hook=reject_duplicate_keys)
    if (not isinstance(row, dict) or type(row.get("databaseId")) is not int
            or row["databaseId"] != run_id
            or row.get("url") != f"https://github.com/{repo}/actions/runs/{run_id}"
            or not isinstance(row.get("headSha"), str) or row["headSha"].lower() != sha.lower()
            or type(row.get("attempt")) is not int or row["attempt"] <= 0):
        raise ValueError
    if row["status"] in ("queued", "in_progress", "waiting", "requested", "pending"):
        if row["conclusion"] not in ("", None):
            raise ValueError
        return None
    if row["status"] != "completed" or not isinstance(row["conclusion"], str):
        raise ValueError
    return row["attempt"], row["conclusion"]


def watch_ci(gh, repo, sha, run_ids):
    """Check every identity first and confirm terminal snapshots before returning."""
    validate_ci(repo, sha, run_ids)
    result = dict(ci="unknown", repo=repo, sha=sha, run_ids=run_ids)
    deadline = time.monotonic() + DEADLINE_SECONDS
    try:
        snapshots = {i: _view(gh, repo, sha, i, deadline) for i in run_ids}
        while None in snapshots.values():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return result
            time.sleep(min(POLL_SECONDS, remaining))
            for i in run_ids:
                if snapshots[i] is None:
                    snapshots[i] = _view(gh, repo, sha, i, deadline)
        for i in run_ids:
            if snapshots[i] != _view(gh, repo, sha, i, deadline):
                return result
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, RecursionError):
        return result
    conclusions = {conclusion for _, conclusion in snapshots.values()}
    if conclusions == {"success"}:
        result["ci"] = "success"
    elif conclusions & {"failure", "cancelled", "timed_out", "startup_failure", "action_required"}:
        result["ci"] = "failure"
    return result

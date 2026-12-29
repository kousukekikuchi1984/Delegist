#!/usr/bin/env python3
"""Deliver only explicitly armed local task outcomes. Never dispatch or replay work."""

import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import stat
import sys
import tempfile
import time

import async_host
import grok_routine

INVALID = (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError)
ACTIONS = ("review", "investigate", "reconcile", "check_merge")
TERMINAL = ("accepted", "rejected", "unknown")


def private_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def store(path, delivery, action=None, *, create=False):
    record = dict(task=path.name, delivery=delivery)
    if action is not None:
        record["action"] = action
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".stage-", delete=False) as out:
        out.write(json.dumps(record, separators=(",", ":")).encode())
        out.flush()
        os.fsync(out.fileno())
    try:
        if create:
            # Never replace an existing arm, even when another process just sent it.
            os.link(out.name, path)
        else:
            os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)
    sync_directory(path.parent)
    return record


def read(path):
    with async_host.open_record(path) as stream:
        row = async_host.load(stream)
    if row["task"] != path.name:
        raise ValueError
    if row["delivery"] in ("pending", "invalid") and set(row) == {"task", "delivery"}:
        return row
    if (row["delivery"] not in ("sending", *TERMINAL) or row["action"] not in ACTIONS
            or set(row) != {"task", "delivery", "action"}):
        raise ValueError
    return row


def payload(task, result):
    if "ci" in result:
        ci = result["ci"]
        action = {"success": "check_merge", "failure": "investigate", "unknown": "reconcile"}[ci]
        return dict(task=task, action=action, ci=ci)
    execution, acceptance = result["execution"], result["acceptance"]
    if execution in ("failed", "unknown"):
        action = "reconcile"
    else:
        action = "review" if acceptance == "accepted" else "investigate"
    return dict(task=task, action=action, execution=execution, acceptance=acceptance)


def process(root, path, config):
    row = read(path)
    if row["delivery"] == "sending":
        # We hold the exclusive service lock. A previous process lost the outcome.
        return store(path, "unknown", row["action"])
    if row["delivery"] != "pending":
        return
    try:
        result = async_host.observe(root, path.name, 0)
    except INVALID:
        return store(path, "invalid")
    if result["lifecycle"] == "running":
        return
    message = payload(path.name, result)
    # Persist and sync the send intent before the first possible external effect.
    store(path, "sending", message["action"])
    try:
        outcome = grok_routine.deliver(config, message)
    except Exception:
        # A transport exception cannot establish whether the request arrived.
        outcome = "unknown"
    return store(path, outcome if outcome in TERMINAL else "unknown", message["action"])


def service_lock(folder):
    fd = os.open(folder / ".service", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    stream = os.fdopen(fd, "rb")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return stream
    except (OSError, ValueError):
        stream.close()
        raise


def serve(root, config, once, interval):
    folder = root / ".delivery"
    with service_lock(folder):
        while True:
            for path in sorted(folder.iterdir()):
                if async_host.TASK.fullmatch(path.name):
                    try:
                        changed = process(root, path, config)
                        if changed:
                            print(json.dumps(changed, separators=(",", ":")), flush=True)
                    except INVALID:
                        # Invalid entries stay closed. A failed final write leaves
                        # the durable intent for reconciliation on the next scan.
                        continue
            if once:
                return
            time.sleep(interval)


def status(root, path, arm):
    if arm and not path.exists():
        async_host.observe(root, path.name, 0)
        try:
            return store(path, "pending", create=True)
        except FileExistsError:
            pass
    row = read(path)
    if row["delivery"] == "sending":
        try:
            with service_lock(path.parent):
                row = read(path)
                if row["delivery"] == "sending":
                    row = store(path, "unknown", row["action"])
        except BlockingIOError:
            pass
    return row


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", required=True, type=Path)
    cmds = p.add_subparsers(dest="command", required=True)
    for name in ("arm", "status"):
        cmds.add_parser(name).add_argument("--task", required=True)
    service = cmds.add_parser("serve")
    service.add_argument("--config", required=True, type=Path)
    service.add_argument("--once", action="store_true")
    service.add_argument("--interval", type=float, default=2)
    args = p.parse_args()
    try:
        private_directory(args.state)
        folder = args.state / ".delivery"
        folder.mkdir(mode=0o700, exist_ok=True)
        private_directory(folder)
        sync_directory(args.state)
        if args.command == "serve":
            if not math.isfinite(args.interval) or not 0 < args.interval <= 86400:
                raise ValueError
            serve(args.state, grok_routine.load_config(args.config), args.once, args.interval)
            return 0
        if not async_host.TASK.fullmatch(args.task):
            raise ValueError
        row = status(args.state, folder / args.task, args.command == "arm")
        async_host.emit(row)
        return 2 if row["delivery"] == "invalid" else 0
    except INVALID:
        if args.command == "serve":
            print("Service unavailable. Check the state directory, configuration and service lock.",
                  file=sys.stderr)
        elif async_host.TASK.fullmatch(args.task):
            async_host.emit(dict(task=args.task, delivery="invalid"))
        else:
            async_host.emit(dict(error="INVALID_REQUEST_OR_STATE"))
        return 2


if __name__ == "__main__":
    sys.exit(main())

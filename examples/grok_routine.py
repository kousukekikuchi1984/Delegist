"""One direct, authenticated POST to the operator's Grok Bot routine."""

import http.client
import json
import os
import re
import stat
from urllib.parse import urlsplit

from orchestrator import reject_duplicate_keys


def _endpoint(config):
    if not isinstance(config, dict) or set(config) != {"url", "key"}:
        raise ValueError
    url, key = config["url"], config["key"]
    if (not isinstance(url, str) or not re.fullmatch(r"[!-~]+", url)
            or any(c in url for c in "#\\")
            or not isinstance(key, str) or not re.fullmatch(r"[!-~]+", key)):
        raise ValueError
    target = urlsplit(url)
    if (target.scheme != "https" or not target.hostname or target.username is not None
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", target.netloc)
            or target.port == 0):
        raise ValueError
    path = target.path or "/"
    if target.query:
        path += "?" + target.query
    return target.hostname, target.port, path


def load_config(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 4096):
                raise ValueError
            data = stream.read(4097)
        if len(data) > 4096:
            raise ValueError
        config = json.loads(data.decode(), object_pairs_hook=reject_duplicate_keys)
        _endpoint(config)
        return config
    except (OSError, ValueError, RecursionError):
        raise ValueError("invalid routine configuration") from None


def deliver(config, payload):
    """Send the host's validated, minimal event once. Never follow redirects."""
    try:
        host, port, path = _endpoint(config)
        body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
        if len(body) > 1024:
            return "unknown"
        connection = http.client.HTTPSConnection(host, port, timeout=10)
        try:
            connection.request("POST", path, body=body, headers={
                "Authorization": "Bearer " + config["key"],
                "Content-Type": "application/json",
            })
            with connection.getresponse() as response:
                return "accepted" if response.status == 200 else "rejected"
        finally:
            connection.close()
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        return "unknown"

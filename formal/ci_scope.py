"""Report whether a PR diff consists only of documentation that needs no proofs."""
import subprocess
import sys

PROOF_DOCUMENTS = {b"docs/architecture.md", b"docs/security.md", b"docs/formal-verification.md"}


def documentation_only(paths: list[bytes]) -> bool:
    return bool(paths) and all(
        path in {b"README.md", b"CONTRIBUTING.md"}
        or (path.startswith(b"docs/") and path.endswith(b".md") and path not in PROOF_DOCUMENTS)
        for path in paths
    )


if __name__ == "__main__":
    changes = subprocess.check_output([
        "git", "diff", "--no-ext-diff", "--name-only", "--no-renames", "-z", sys.argv[1], "HEAD", "--"
    ])
    paths = changes.split(b"\0")[:-1]
    print("false" if documentation_only(paths) else "true")

"""Install the packaged native binary, then reject a corrupt artifact."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("version")
parser.add_argument("target")
parser.add_argument("binary", type=Path)
args = parser.parse_args()
binary = args.binary.resolve(strict=True)
with tempfile.TemporaryDirectory() as directory:
    base = Path(directory)
    assets, destination = base / "assets", base / "bin"
    subprocess.run(
        [
            "sh",
            ROOT / "scripts/package-release.sh",
            args.version,
            args.target,
            binary,
            assets,
        ],
        check=True,
    )
    env = {
        **os.environ,
        "DELEGIST_INSTALL_DIR": str(destination),
        "DELEGIST_RELEASE_DIR": str(assets),
    }
    install = ["sh", ROOT / "install.sh", args.version]
    subprocess.run(install, env=env, check=True)
    for name in ("dispatch", "delegist"):
        out = subprocess.run(
            [destination / name, "--help"], check=True, capture_output=True
        )
        assert b"dispatch doctor" in out.stdout
    (asset,) = [file for file in assets.iterdir() if file.suffix != ".sha256"]
    with asset.open("ab") as f:
        f.write(b"corrupt")
    result = subprocess.run(install, env=env, capture_output=True)
    assert result.returncode != 0 and b"checksum mismatch" in result.stderr
    assert (destination / "dispatch").read_bytes() == binary.read_bytes()
print("Versioned installation and corrupt artifact rejection passed")

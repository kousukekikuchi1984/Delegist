"""Install the packaged native binary, then reject a corrupt artifact."""

import argparse
from hashlib import sha256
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
    destination.mkdir()
    (destination / "dispatch").write_bytes(b"old installation")
    (destination / "delegist").symlink_to("dispatch")
    subprocess.run(install, env=env, check=True)
    name = destination / "delegist"
    assert not name.is_symlink()
    assert (destination / "dispatch").read_bytes() == b"old installation"
    out = subprocess.run([name, "--help"], check=True, capture_output=True)
    assert b"delegist doctor" in out.stdout
    version = subprocess.run([name, "--version"], check=True, capture_output=True)
    assert version.stdout == f"delegist {args.version.removeprefix('v')}\n".encode()
    assert not version.stderr
    os_name = "macos" if args.target.endswith("-apple-darwin") else "linux"
    arch = args.target.split("-", 1)[0]
    asset = assets / f"delegist-{args.version}-{os_name}-{arch}"
    checksum = assets / f"{asset.name}.sha256"
    assert set(assets.iterdir()) == {asset, checksum}
    assert checksum.read_text() == sha256(binary.read_bytes()).hexdigest() + "\n"
    with asset.open("ab") as f:
        f.write(b"corrupt")
    result = subprocess.run(install, env=env, capture_output=True)
    assert result.returncode != 0 and b"checksum mismatch" in result.stderr
    assert (destination / "delegist").read_bytes() == binary.read_bytes()
print("Versioned installation and corrupt artifact rejection passed")

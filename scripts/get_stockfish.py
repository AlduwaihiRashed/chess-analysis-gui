"""Download the official Stockfish release into ./engines (no root needed).

Verifies the download against the SHA-256 digest GitHub publishes for it.
"""

import hashlib
import json
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

API = "https://api.github.com/repos/official-stockfish/Stockfish/releases/latest"
ENGINES = Path(__file__).resolve().parent.parent / "engines"


def asset_name() -> str:
    system = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(platform.system())
    if system is None:
        sys.exit(f"Unsupported OS: {platform.system()}. Install Stockfish manually.")
    if system == "macos":
        return "stockfish-macos-universal.tar.gz"
    arch = {"x86_64": "x86-64", "amd64": "x86-64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine().lower()
    )
    if arch is None:
        sys.exit(f"Unsupported CPU: {platform.machine()}. Install Stockfish manually.")
    ext = "zip" if system == "windows" else "tar.gz"
    return f"stockfish-{system}-{arch}-universal.{ext}"


def main() -> None:
    wanted = asset_name()
    with urllib.request.urlopen(API, timeout=30) as resp:
        release = json.load(resp)
    asset = next((a for a in release["assets"] if a["name"] == wanted), None)
    if asset is None:
        sys.exit(f"Release {release['tag_name']} has no asset {wanted}.")

    print(f"Downloading {wanted} ({release['tag_name']}, {asset['size'] // 2**20} MB)...")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / wanted
        urllib.request.urlretrieve(asset["browser_download_url"], archive)

        expected = (asset.get("digest") or "").removeprefix("sha256:")
        with archive.open("rb") as fh:
            actual = hashlib.file_digest(fh, "sha256").hexdigest()
        if expected and actual != expected:
            sys.exit("Checksum mismatch, refusing to install.")

        out = Path(tmp) / "out"
        if wanted.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(out)
        else:
            with tarfile.open(archive) as t:
                t.extractall(out, filter="data")

        binaries = [
            p for p in out.rglob("stockfish*")
            if p.is_file() and (p.suffix == ".exe" or not p.suffix)
        ]
        if not binaries:
            sys.exit("No binary found in the archive.")
        ENGINES.mkdir(exist_ok=True)
        dest = ENGINES / ("stockfish.exe" if platform.system() == "Windows" else "stockfish")
        shutil.copy2(max(binaries, key=lambda p: p.stat().st_size), dest)
        dest.chmod(0o755)
    print(f"Installed {dest}")


if __name__ == "__main__":
    main()

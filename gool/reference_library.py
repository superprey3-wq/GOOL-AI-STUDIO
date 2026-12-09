"""Local character reference library. No GPU or network required."""
import argparse
import hashlib
import json
import re
import shutil
import struct
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = re.compile(r"[a-z0-9_-]{1,40}")
PNG = b"\x89PNG\r\n\x1a\n"


def fingerprint(path):
    data = Path(path).read_bytes()
    if len(data) < 33 or data[:8] != PNG or data[12:16] != b"IHDR":
        raise ValueError("Expected PNG reference image")
    w, h = struct.unpack(">II", data[16:24])
    if not (1 <= w <= 8192 and 1 <= h <= 8192):
        raise ValueError("Invalid reference dimensions")
    return hashlib.sha256(data).hexdigest()


def reference_path(key, root=ROOT):
    if not KEY.fullmatch(key):
        raise ValueError("Invalid character key")
    return root / "assets" / "characters" / key / "approved.png"


def install(key, source, root=ROOT):
    canon = json.loads((root / "gool/canon.json").read_text(encoding="utf-8"))
    if key not in canon["characters"]:
        raise ValueError("Unknown character")
    digest = fingerprint(source)
    dest = reference_path(key, root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if fingerprint(dest) != digest:
            raise FileExistsError("Approved reference already exists; archive it manually first")
        return digest
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        tmp = Path(td) / "reference.png"
        shutil.copyfile(source, tmp)
        if fingerprint(tmp) != digest:
            raise ValueError("Source changed during copy")
        import os
        try:
            os.link(tmp, dest)
        except FileExistsError:
            if fingerprint(dest) != digest:
                raise
    return digest


def stage_approved(key, dest, root=ROOT):
    """Copy approved image to render directory; reject stale render references."""
    source = reference_path(key, root)
    if not source.exists():
        return False
    digest = fingerprint(source)
    if dest.exists():
        if fingerprint(dest) != digest:
            raise ValueError(f"{key}: render reference differs from approved image; use new output")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", nargs=2, metavar=("CHARACTER", "PNG"))
    args = parser.parse_args()
    if args.install:
        print(install(*args.install))
    else:
        canon = json.loads((ROOT / "gool/canon.json").read_text(encoding="utf-8"))
        for key, ch in canon["characters"].items():
            path = reference_path(key)
            print(ch["name"], fingerprint(path) if path.exists() else "NOT APPROVED")


if __name__ == "__main__":
    main()

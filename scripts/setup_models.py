"""Download the v2 model files listed in installer/catalog.json, resumably, and verify them.

    venv311\\Scripts\\python.exe scripts\\setup_models.py                 # the default v2 stack
    venv311\\Scripts\\python.exe scripts\\setup_models.py flux-kontext    # one model (non-commercial)
    venv311\\Scripts\\python.exe scripts\\setup_models.py --list

Safety: only https downloads from huggingface.co and github.com are allowed; files go only
to the catalog's install_path under this repository; each file is checked against the
catalog's exact byte size (and sha256 where the catalog has one) before it is kept.
Interrupted downloads resume from where they stopped.
"""
import argparse
import hashlib
import json
import re
import http.client
import sys
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "installer" / "catalog.json"
DEFAULT = ["wan2.2-ti2v-5b", "flux-schnell", "ace-step-3.5b", "rife-esrgan"]
ALLOWED_HOSTS = {"huggingface.co", "github.com"}


def file_url(f: dict) -> str:
    if "url" in f:
        return f["url"]
    return f"https://huggingface.co/{f['hf_repo']}/resolve/main/{f['file']}"


def safe_dest(f: dict) -> Path:
    dest = (ROOT / f["install_path"] / Path(f["file"]).name).resolve()
    if ROOT.resolve() not in dest.parents:
        raise ValueError(f"install_path escapes the repository: {f['install_path']}")
    return dest


def check_url(url: str) -> None:
    u = urlparse(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"refusing to download from {url}: only https from {sorted(ALLOWED_HOSTS)}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def valid_file(path, want, digest=None):
    return (path.is_file() and want is not None and want > 0
            and path.stat().st_size == want
            and (not digest or sha256(path) == digest))


def download(url: str, dest: Path, want: int, attempts: int = 60, digest=None) -> None:
    check_url(url)
    if not want or want <= 0:
        raise ValueError("Expected positive catalog size")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    if valid_file(dest, want, digest):
        return
    if dest.exists():
        if not part.exists() and dest.stat().st_size < want:
            dest.replace(part)
        else:
            dest.unlink()
    for attempt in range(attempts):
        if valid_file(part, want, digest):
            part.replace(dest)
            return
        have = part.stat().st_size if part.exists() else 0
        if have >= want:
            part.unlink()
            have = 0
        req = urllib.request.Request(url, headers={"User-Agent": "ai-video-studio-setup",
                                                   "Accept-Encoding": "identity"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status == 206:
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
                    if not match or tuple(map(int, match.groups())) != (have, want-1, want):
                        raise OSError("Unexpected Content-Range")
                    mode = "ab"
                elif r.status == 200:
                    mode = "wb"
                    have = 0
                else:
                    raise OSError(f"Unexpected HTTP status {r.status}")
                with open(part, mode) as out:
                    while chunk := r.read(1 << 20):
                        have += len(chunk)
                        if have > want:
                            raise OSError("Response exceeds catalog size")
                        out.write(chunk)
            if valid_file(part, want, digest):
                part.replace(dest)
                return
        except (OSError, http.client.HTTPException) as e:
            print(f"    retry {attempt + 1}: {e}", flush=True)
        if attempt + 1 < attempts:
            time.sleep(min(30, 2 + attempt))
    raise OSError(f"Download incomplete or invalid: {dest.name}; partial retained")


def download_hf(f, dest, want, digest=None):
    """Use the official Hub transport; publish only verified files."""
    from huggingface_hub import hf_hub_download
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / ".gool-hf"
    staging.mkdir(exist_ok=True)
    source = Path(hf_hub_download(repo_id=f["hf_repo"], filename=f["file"],
                                  local_dir=staging))
    if not valid_file(source, want, digest):
        raise OSError(f"Hub file does not match catalog: {dest.name}")
    os.replace(source, dest)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*", help="catalog ids (default: the v2 stack)")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    catalog = {m["id"]: m for m in json.loads(CATALOG.read_text(encoding="utf-8"))["models"]}
    if args.list:
        for m in catalog.values():
            if m.get("files"):
                nc = "  [NON-COMMERCIAL]" if m.get("non_commercial") else ""
                print(f"  {m['id']:<16} {m['size_gb']:>5} GB  {m.get('license', '?')}{nc}")
        return 0
    ids = args.models or DEFAULT
    bad = 0
    for mid in ids:
        m = catalog.get(mid)
        if not m or not m.get("files"):
            print(f"unknown or non-downloadable model: {mid}")
            return 2
        if m.get("non_commercial"):
            print(f"NOTE: {m['name']} is licensed for non-commercial use only.")
        for f in m["files"]:
            url, dest, want = file_url(f), safe_dest(f), f.get("bytes")
            check_url(url)
            if valid_file(dest, want, f.get("sha256")):
                print(f"  ok   {dest.name}")
                continue
            print(f"  get  {dest.name} ({(want or 0) / 1e9:.2f} GB)", flush=True)
            try:
                if "hf_repo" in f and "url" not in f:
                    download_hf(f, dest, want, f.get("sha256"))
                else:
                    download(url, dest, want, digest=f.get("sha256"))
            except (OSError, ValueError, ImportError) as exc:
                print(f"  BAD {dest.name}: {exc}")
                return 1
            size = dest.stat().st_size
            ok = (not want or size == want) and (not f.get("sha256") or sha256(dest) == f["sha256"])
            print(f"  {'ok' if ok else 'BAD'}  {dest.name} {size} bytes")
            bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

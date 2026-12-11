"""Fetch QNX packages (and their dependency closure) from QNX's public apk repo and unpack them into a staging
directory that mkqnximage can add to the image (--extra-dirs), or that qcc can compile against (headers, libs).

usage: python3 fetch_apks.py --ver 8.0.5 --arch x86_64 --out ~/qnx-stage onnxruntime onnxruntime-dev
Packages are apk v2 (concatenated gzip tar segments); unpacked with `tar -xzif`.
"""
import argparse
import gzip
import io
import subprocess
import tarfile
import urllib.request
from pathlib import Path

BASE = "https://repo.oss.qnx.com"


def load_index(vers, arch):
    """vers: comma list, preferred first; packages missing from a newer repo fall back to older ones."""
    pkgs, provides = {}, {}
    for ver in reversed(vers.split(",")):  # load oldest first so preferred versions overwrite
        for repo in ("core", "extra"):
            raw = gzip.decompress(urllib.request.urlopen(f"{BASE}/{ver}/{repo}/{arch}/APKINDEX.tar.gz").read())
            idx = tarfile.open(fileobj=io.BytesIO(raw)).extractfile("APKINDEX").read().decode()
            for block in idx.split("\n\n"):
                p = {}
                for line in block.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        p[k] = v
                if "P" not in p:
                    continue
                p["repo"], p["ver"] = repo, ver
                pkgs[p["P"]] = p  # later entries (newer) win
                for prov in p.get("p", "").split():
                    provides[prov.split("=")[0]] = p["P"]
    return pkgs, provides


def closure(names, pkgs, provides):
    seen, todo, missing = [], list(names), []
    while todo:
        n = todo.pop()
        name = provides.get(n, n) if n not in pkgs else n
        if name in seen:
            continue
        if name not in pkgs:
            missing.append(n)
            continue
        seen.append(name)
        for d in pkgs[name].get("D", "").split():
            if d.startswith("!"):
                continue
            todo.append(d.split("=")[0].split(">")[0].split("<")[0])
    return seen, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ver", default="8.0.5")
    ap.add_argument("--arch", default="x86_64")
    ap.add_argument("--out", required=True)
    ap.add_argument("--skip", default="", help="comma list of packages assumed present on the target")
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    cache = out.parent / (out.name + "-apks")
    out.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    pkgs, provides = load_index(a.ver, a.arch)
    names, missing = closure(a.names, pkgs, provides)
    skip = set(filter(None, a.skip.split(",")))
    total = 0
    for n in names:
        if n in skip:
            continue
        p = pkgs[n]
        f = cache / f"{n}-{p['V']}.apk"
        if not f.exists():
            urllib.request.urlretrieve(f"{BASE}/{p['ver']}/{p['repo']}/{a.arch}/{n}-{p['V']}.apk", f)
        subprocess.run(["tar", "--warning=no-unknown-keyword", "-xzif", str(f), "-C", str(out), "--exclude=.PKGINFO", "--exclude=.SIGN*",
                        "--exclude=.pre-*", "--exclude=.post-*", "--exclude=.trigger"], check=True)
        total += f.stat().st_size
        print(f"{n} {p['V']} [{p['ver']}] ({f.stat().st_size // 1024} KiB)")
    print(f"{len(names)} packages, {total // 1048576} MiB downloaded -> {out}")
    if missing:
        print("unresolved (expected from the SDP/base image):", " ".join(sorted(set(missing))))


if __name__ == "__main__":
    main()

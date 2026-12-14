"""Code links that cannot rot. The README links functions like this:

    [`control_thread`](https://github.com/AbrahamPaulJ/lerobot-qnx/blob/v1.0/src/armd.c#L428-L482)

The link text is the function's name, the URL pins a tag and a line range. This tool finds each named function in
the file at HEAD and

  --check   fails if any link's line range is not exactly that function (run by `make check`)
  --write   rewrites the line ranges (and, with --ref NAME, the tag or commit) in place

usage: python tools/permalinks.py --check | --write [--ref v1.0] [files...]     default file: README.md
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[`(\w+)`\]\((https://github\.com/[\w.-]+/[\w.-]+/blob/)([\w.-]+)/([\w./-]+)#L(\d+)-L(\d+)\)")


def find(path, symbol):
    """(first line, last line) of the C function `symbol` defined in path: from its signature to its closing brace."""
    lines = (ROOT / path).read_text(encoding="utf-8").split("\n")
    sig = re.compile(r"^[A-Za-z_][\w\s\*]*\b" + re.escape(symbol) + r"\s*\(")
    for i, l in enumerate(lines):
        if sig.match(l) and not l.rstrip().endswith(";"):
            for j in range(i, len(lines)):
                if lines[j].startswith("}") or (j == i and l.rstrip().endswith("}")):
                    return i + 1, j + 1
    return None


def main():
    args = sys.argv[1:]
    ref = args[args.index("--ref") + 1] if "--ref" in args else None
    files = [a for a in args if not a.startswith("--") and a != ref] or ["README.md"]
    write = "--write" in args
    bad = n = 0
    for f in files:
        text = (ROOT / f).read_text(encoding="utf-8")

        def fix(m):
            nonlocal bad, n
            n += 1
            symbol, base, old_ref, path, a, b = m.groups()
            got = find(path, symbol) if (ROOT / path).exists() else None
            if got is None:
                bad += 1
                print(f"{f}: no function `{symbol}` in {path}")
                return m.group(0)
            if (int(a), int(b)) != got and not write:
                bad += 1
                print(f"{f}: `{symbol}` is at {path}#L{got[0]}-L{got[1]}, the link says L{a}-L{b}")
            return f"[`{symbol}`]({base}{ref or old_ref}/{path}#L{got[0]}-L{got[1]})"

        new = LINK.sub(fix, text)
        if write and new != text:
            (ROOT / f).write_bytes(new.encode("utf-8"))
    print(f"code links: {n} checked, {'all point at the function they name' if not bad else str(bad) + ' WRONG'}"
          + (" (rewritten)" if write else ""))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

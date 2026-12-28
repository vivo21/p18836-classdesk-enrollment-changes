#!/usr/bin/env python
"""Rebuild MANIFEST.sha256 for the currently checked-out branch."""
import hashlib
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def main():
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    paths = sorted(
        item.decode("utf-8")
        for item in raw.split(b"\0")
        if item and item.decode("utf-8") != "MANIFEST.sha256"
    )
    lines = []
    for relative in paths:
        digest = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        lines.append(f"{digest}  {relative}")
    (ROOT / "MANIFEST.sha256").write_bytes(
        ("\n".join(lines) + "\n").encode("utf-8")
    )
    print(f"wrote MANIFEST.sha256 with {len(lines)} entries")


if __name__ == "__main__":
    main()

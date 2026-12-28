#!/usr/bin/env python
"""Run the independent verifier against the local PostgreSQL test database."""
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("CLASS_DESK_DB_NAME", "classdesk_verify")
    os.environ.setdefault("CLASS_DESK_DB_HOST", "127.0.0.1")
    os.environ.setdefault("CLASS_DESK_DB_PORT", "5433")
    os.environ.setdefault("CLASS_DESK_DB_USER", "postgres")
    if not os.environ.get("CLASS_DESK_DB_PASSWORD"):
        print("请先在本机环境变量中设置 CLASS_DESK_DB_PASSWORD，再运行 verifier。")
        return 2
    command = [
        sys.executable,
        str(ROOT / "manage.py"),
        "test",
        "verifier",
        "--verbosity",
        "2",
        "--noinput",
        *sys.argv[1:],
    ]
    return subprocess.call(command, cwd=str(ROOT), env=os.environ.copy())


if __name__ == "__main__":
    raise SystemExit(main())

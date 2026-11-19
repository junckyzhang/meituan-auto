"""Offline preflight and source consistency checks; no browser/merchant activity."""
import ast
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    for directory in ("backend", "scripts", "tests"):
        for path in (ROOT / directory).rglob("*.py"):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for path in (ROOT / "docs/b0").glob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    json.loads((ROOT / 'chrome-extension/manifest.json').read_text())
    for path in list((ROOT / "frontend/assets").iterdir()) + list((ROOT / 'chrome-extension').iterdir()):
        if path.suffix not in {".js", ".mjs"}:
            continue
        subprocess.run(["node", "--check", str(path)], check=True)
    for name in ("login.py", "collect_traffic.py", "collect_promo.py", "collect_products.py",
                 "collect_all.py", "adjust_bid.py", "analyze_today.py", "data_store.py", "setup_cron.sh"):
        baseline = subprocess.check_output(["git", "show", "HEAD:" + name], cwd=ROOT)
        if baseline != (ROOT / name).read_bytes():
            raise RuntimeError("Legacy source changed: " + name)
    print("Syntax, JSON documents and 9 untouched legacy files: verified")
    print("Docker available:", bool(shutil.which("docker")))
    print("PostgreSQL CLI available:", bool(shutil.which("psql")))
    print("This check does not establish live database, queue or browser availability.")


if __name__ == "__main__":
    main()

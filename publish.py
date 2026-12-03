#!/usr/bin/env python3
"""Publish a morning or closing A-share briefing JSON into the public GitHub Pages repo."""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def rebuild_manifest():
    days = []
    if DATA_DIR.exists():
        for d in sorted(DATA_DIR.iterdir(), reverse=True):
            if not d.is_dir() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name):
                continue
            m_file = d / "morning.json"
            c_file = d / "close.json"
            if not m_file.exists() and not c_file.exists():
                continue
            dt = datetime.date.fromisoformat(d.name)
            entry = {
                "date": d.name,
                "weekday": WEEKDAYS[dt.weekday()],
                "morning": m_file.exists(),
                "close": c_file.exists(),
            }
            if c_file.exists():
                try:
                    c = json.loads(c_file.read_text(encoding="utf-8"))
                    entry["cycle"] = c.get("cycle", "")
                except Exception:
                    pass
            days.append(entry)
    manifest = {
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S +08:00"),
        "days": days,
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def sanitize_check(raw: str):
    forbidden = ["/Users/", "SCT", "pushplus_token", "wecom_webhook", "sk-", "gho_"]
    for pat in forbidden:
        if pat in raw:
            sys.exit(f"Refused to publish: detected sensitive or local-path pattern ({pat!r}).")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--kind", required=True, choices=["morning", "close"])
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--push", action="store_true", help="git add, commit, and push to origin main")
    a = p.parse_args()

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.date):
        sys.exit("Invalid --date, expected YYYY-MM-DD")

    raw = a.input.read_text(encoding="utf-8")
    sanitize_check(raw)
    obj = json.loads(raw)

    target_dir = DATA_DIR / a.date
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{a.kind}.json"
    target.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = rebuild_manifest()
    print(f"Published {target.relative_to(ROOT)} (total archived days: {len(manifest['days'])})")

    if a.push:
        rel_files = [str(target.relative_to(ROOT)), "data/manifest.json"]
        subprocess.run(["git", "-C", str(ROOT), "add", *rel_files], check=True)
        diff = subprocess.run(["git", "-C", str(ROOT), "diff", "--cached", "--quiet"])
        if diff.returncode == 0:
            print("No changes to commit.")
            return
        label = "早盘消息" if a.kind == "morning" else "短线收盘复盘"
        subprocess.run(
            [
                "git", "-C", str(ROOT),
                "-c", "user.name=BigA-Lab Bot",
                "-c", "user.email=bot@biga-lab.github.io",
                "commit", "-m", f"publish({a.date}): {label}",
            ],
            check=True,
        )
        subprocess.run(["git", "-C", str(ROOT), "push", "origin", "main"], check=True)
        print(f"Pushed to origin/main -> https://biga-lab.github.io/bigAshare-letter/#{a.date}/{a.kind}")


if __name__ == "__main__":
    main()

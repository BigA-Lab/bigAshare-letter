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


def _parse_tier_range(tier: str):
    m = re.match(r"^(\d+)\s*[-–—~至]\s*(\d+)板", tier.strip())
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return range(min(lo, hi), max(lo, hi) + 1)
    m = re.match(r"^(\d+)板", tier.strip())
    if m:
        n = int(m.group(1))
        return range(n, n + 1)
    return range(0, 0)


def validate_close_consistency(obj: dict):
    """Hard gate for close recaps: prevent market-wide vs sector-level ladder contradictions."""
    sectors = obj.get("ladder_by_sector") or []
    if not sectors:
        return

    errors = []
    summary = (obj.get("ladder_summary") or "").strip()
    if not summary:
        errors.append("缺少必填字段 ladder_summary（必须先给出全市场连板总览，再分板块拆分）。")

    # 1. Aggregate actual consecutive-board counts (>=2板) across all sectors
    market_counts = {}
    for sec in sectors:
        for row in sec.get("tiers") or []:
            if row.get("empty"):
                continue
            tier = (row.get("tier") or "").strip()
            m = re.match(r"^(\d+)板(?:\((\d+)\))?$", tier)
            if m:
                board_n = int(m.group(1))
                cnt = int(m.group(2)) if m.group(2) else 1
                if board_n >= 2:
                    market_counts[board_n] = market_counts.get(board_n, 0) + cnt

    total_consec = sum(market_counts.values())

    # 2. Cross-check ladder_summary numbers against aggregated sector counts
    if summary and market_counts:
        m_tot = re.search(r"共\s*(\d+)\s*只连板", summary)
        if m_tot and int(m_tot.group(1)) != total_consec:
            errors.append(
                f"ladder_summary 写「共 {m_tot.group(1)} 只连板」，但分板块加总为 {total_consec} 只（{market_counts}）。"
            )
        summary_tiers = {int(b): int(c) for b, c in re.findall(r"(\d+)板\((\d+)\)", summary)}
        for b, c in summary_tiers.items():
            actual = market_counts.get(b, 0)
            if actual != c:
                errors.append(f"ladder_summary 写「{b}板({c})」，但分板块加总为 {actual} 只。")
        for b, actual in sorted(market_counts.items(), reverse=True):
            if b >= 3 and b not in summary_tiers:
                errors.append(f"分板块存在 {b}板({actual})，但 ladder_summary 未列出 {b}板({actual})。")

    # 2b. Cross-check market_ladder (required when ladder_by_sector is present) against aggregated sector counts
    mladder = obj.get("market_ladder") or []
    if not mladder:
        errors.append("缺少必填字段 market_ladder（必须提供独立的全市场连板天梯卡片数据）。")
    elif market_counts:
        ml_counts = {}
        for row in mladder:
            if row.get("empty"):
                overlaps = [b for b in _parse_tier_range(row.get("tier", "")) if market_counts.get(b, 0) > 0]
                if overlaps:
                    errors.append(f"market_ladder 标注「{row.get('tier')}」全市场断层，但分板块存在 {overlaps} 板。")
                continue
            m = re.match(r"^(\d+)板(?:\((\d+)\))?$", (row.get("tier") or "").strip())
            if m:
                b, c = int(m.group(1)), int(m.group(2)) if m.group(2) else 1
                if b >= 2:
                    ml_counts[b] = ml_counts.get(b, 0) + c
        if ml_counts != market_counts:
            errors.append(f"market_ladder 板位统计 {ml_counts} 与分板块加总 {market_counts} 不一致。")

    # 3. Ensure sector-level empty gaps that exist in OTHER sectors explicitly say "本板块"
    for sec in sectors:
        sec_name = sec.get("sector", "未命名板块")
        badge = sec.get("badge", "")
        has_cross_sector_overlap = False
        for row in sec.get("tiers") or []:
            if not row.get("empty"):
                continue
            tier = (row.get("tier") or "").strip()
            text = row.get("text", "")
            overlaps = [b for b in _parse_tier_range(tier) if market_counts.get(b, 0) > 0]
            if overlaps:
                has_cross_sector_overlap = True
                if "本板块" not in text and "板块内" not in text:
                    errors.append(
                        f"板块「{sec_name}」的断层行「{tier}」未注明「本板块」，但其他板块存在 {overlaps} 板，易与全市场口径冲突。"
                    )
        if has_cross_sector_overlap and "缺" in badge and "本板块" not in badge and "板块内" not in badge:
            errors.append(
                f"板块「{sec_name}」的标签「{badge}」未注明「本板块」，但其他板块存在对应板位。"
            )

    if errors:
        msg = "Refused to publish close recap due to ladder consistency errors:\n- " + "\n- ".join(errors)
        sys.exit(msg)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--kind", required=True, choices=["morning", "close"])
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--push", action="store_true", help="git add, commit, and push to origin main")
    p.add_argument("--check-only", action="store_true", help="run sanitize & consistency checks only")
    a = p.parse_args()

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.date):
        sys.exit("Invalid --date, expected YYYY-MM-DD")

    raw = a.input.read_text(encoding="utf-8")
    sanitize_check(raw)
    obj = json.loads(raw)
    if a.kind == "close":
        validate_close_consistency(obj)
    if a.check_only:
        print(f"Validation OK: {a.input} ({a.kind})")
        return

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
        subprocess.run(["git", "-C", str(ROOT), "pull", "--rebase", "origin", "main"], check=True)
        subprocess.run(["git", "-C", str(ROOT), "push", "origin", "main"], check=True)
        print(f"Pushed to origin/main -> https://biga-lab.github.io/bigAshare-letter/#{a.date}/{a.kind}")


if __name__ == "__main__":
    main()

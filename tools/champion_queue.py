#!/usr/bin/env python3
"""Rank which champion sheet needs work next, and say why.

Offline and read-only. It measures the real rendered packs, so a file that
exists but is cut off in the prompt still counts as a problem.

    python tools/champion_queue.py
    python tools/champion_queue.py --changed "Ekko,Darius"   # touched by a new patch
"""
import argparse
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ui"))
import packs  # noqa: E402

POOL_FILE = os.path.join(ROOT, "knowledge", "matchups", "champion_pool.json")
SOURCE_FILE = os.path.join(ROOT, "knowledge", "matchups", "curated_role_exploits.json")

# Order of work, not measured values: no advice is worse than half the advice,
# half is worse than thin, and so on.
POINTS = {"missing": 100, "cut off": 80, "thin": 60, "patch changed": 50,
          "weak evidence": 40, "stale": 30, "evidence not rated": 25,
          "medium evidence": 15, "not reviewed by owner": 10}
ACTIONS = {"missing": "research and write the sheet",
           "cut off": "shorten it until every entry fits",
           "thin": "add the missing calls, facts and items",
           "patch changed": "compare its facts with the new patch notes",
           "weak evidence": "find a real specialist for this role",
           "stale": "recheck sources and ability facts",
           "evidence not rated": "rate its sources",
           "medium evidence": "close the known gap",
           "not reviewed by owner": "go through the lines with the owner"}
WEIGHT = {1: 1.5, 2: 1.0, 3: 0.5}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def problems(pack, record, today, stale_days, changed):
    """Return the list of problem names for one champion and role."""
    if not pack:
        return ["missing"]
    found = []
    _, manifest = packs.pack_prompt(pack, with_manifest=True)
    if manifest["truncated"]:
        found.append("cut off")
    if (len(pack.get("decisionRules") or []) < 3 or len(pack.get("mechanics") or []) < 2
            or not pack.get("heuristics")):
        found.append("thin")
    if changed:
        found.append("patch changed")
    level = (record.get("evidence") or {}).get("level")
    if level != "strong":
        found.append(level + " evidence" if level in ("weak", "medium") else "evidence not rated")
    try:
        age = (today - datetime.date.fromisoformat(str(pack.get("retrieved", "")))).days
    except ValueError:
        age = None
    if age is None or age > stale_days:
        found.append("stale")
    if not record.get("ownerReviewed"):
        found.append("not reviewed by owner")
    return found


def rank(pool, records, today, changed=(), select=None):
    """Return pool rows, most urgent first."""
    select = select or (lambda champ, role: packs.select_pack(champ, role, require_role=True))
    changed = {name.strip().casefold() for name in changed if name.strip()}
    rows = []
    for item in pool["champions"]:
        pack = select(item["champion"], item["role"])
        record = records.get((pack or {}).get("packId"), {})
        found = problems(pack, record, today, pool.get("staleAfterDays", 60),
                         item["champion"].casefold() in changed)
        score = sum(POINTS[name] for name in found) * WEIGHT.get(item.get("priority"), 1.0)
        main = max(found, key=POINTS.get) if found else None
        rows.append({"champion": item["champion"], "role": item["role"],
                     "priority": item.get("priority"), "score": score, "problems": found,
                     "next": ACTIONS[main] if main else "nothing",
                     "gap": (record.get("evidence") or {}).get("gap", "")})
    return sorted(rows, key=lambda row: (-row["score"], row["champion"], row["role"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--changed", default="", help="comma-separated champions changed by a patch")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = rank(read_json(POOL_FILE), read_json(SOURCE_FILE)["packs"],
                datetime.date.today(), args.changed.split(","))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for index, row in enumerate(rows, 1):
        print("%2d. %-10s %-7s %4d  %s -> %s%s" % (
            index, row["champion"], row["role"], row["score"],
            ", ".join(row["problems"]) or "ok", row["next"],
            "  [%s]" % row["gap"] if row["gap"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

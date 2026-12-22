"""Check the profile writers' files (PROFILE_BRIEF.md); --keep moves the good lines into profiles/<file>.jsonl.

    python scripts/profiles_check.py cn-000 cn-001     # these files, every problem with its line
    python scripts/profiles_check.py --keep             # every finished file
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN, OUT, KEPT = ROOT / ".cache/profiles/in", ROOT / ".cache/profiles/out", ROOT / "profiles"
STANDING = {"global500", "sp500", "ftse100", "dax40", "nikkei225", "asx200", "hsi", "little_giant", "single_champion", "985", "211",
            "double_first_class", "russell_group", "group_of_eight", "ivy_league", "big_four", "mbb", "magic_circle"}
OWN = {"state", "private", "foreign", "public"}
INDUSTRIES = {x.split("\t")[0] for x in (ROOT / "data/industries.tsv").read_text(encoding="utf-8").splitlines() if x and x[0] != "#"}
PUFF = re.compile(r"致力于|卓越|一站式|领先的|行业领先|全球领先|领军|龙头|知名的?企业|赋能|world-class|\bleading\b|innovative|cutting-edge|renowned|state-of-the-art|premier\b", re.I)
MOVING = re.compile(r"员工(约|超|逾|近)?\s*\d|\d+\s*(余|多)?(名|位)员工|营(业收入|收)[^，。]{0,6}\d|市值[^，。]{0,6}\d|\d[\d,]*\+?\s*(employees|staff|people)\b|revenue of|(最新|近日|今年|去年)")


def rows(f: Path) -> list[list[str]]:
    return [x.split("\t") for x in f.read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def check(name: str) -> tuple[list[dict], list[str]]:
    src = rows(IN / f"{name}.tsv")[1:]
    ids = {r[0]: r for r in src}
    good, bad, seen = [], [], set()
    zh = name.startswith("cn")
    for n, r in enumerate(rows(OUT / f"{name}.tsv"), 1):
        r = [x.strip() for x in r]
        r += [""] * (7 - len(r))
        errs = []
        if len(r) != 7:
            errs.append(f"{len(r)} columns, not 7")
        if r[0] not in ids or r[0] in seen:
            errs.append(f"id {r[0]!r} not in the input, or twice")
        if errs:
            bad.append(f"{name}:{n} " + "; ".join(errs))
            continue
        seen.add(r[0])
        tags = [x.strip() for x in r[1].split(",") if x.strip()]
        if not tags or len(tags) > 4 or set(tags) - INDUSTRIES:
            errs.append(f"industries {r[1]!r}: {sorted(set(tags) - INDUSTRIES) or '1 to 4 needed'}")
        for label, x, top in (("business", r[2], 45 if zh else 130), ("intro", r[3], 125 if zh else 380)):
            if len(x) > top:
                errs.append(f"{label} is {len(x)} characters, at most {top}")
            for rx, why in ((PUFF, "praise"), (MOVING, "a figure or word that dates")):
                m = rx.search(x)
                if m:
                    errs.append(f"{label}: {why} ({m.group(0)})")
        if r[4] and not re.fullmatch(r"1[0-9]{3}|20[0-2]\d", r[4]):
            errs.append(f"founded {r[4]!r}")
        st = [x.strip() for x in r[5].split(",") if x.strip()]
        if set(st) - STANDING:
            errs.append(f"standing {sorted(set(st) - STANDING)}")
        if r[6] and r[6] not in OWN:
            errs.append(f"ownership {r[6]!r}")
        if errs:
            bad.append(f"{name}:{n} {ids[r[0]][1]}: " + "; ".join(errs))
        else:
            good.append({"name": ids[r[0]][1], "industries": tags, "business": r[2], "intro": r[3],
                         "founded": int(r[4]) if r[4] else None, "standing": st, "ownership": r[6]})
    missing = [i for i in ids if i not in seen]
    if missing:
        bad.append(f"{name}: {len(missing)} lines missing, from {missing[0]}")
    return good, bad


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--keep"]
    names = args or sorted(p.stem for p in OUT.glob("*.tsv") if (IN / p.name).exists())
    kept = total = 0
    problems: list[str] = []
    for n in names:
        if not (OUT / f"{n}.tsv").exists():
            problems.append(f"{n}: not written")
            continue
        good, bad = check(n)
        problems += bad
        total += len(good)
        if "--keep" in sys.argv and good:
            KEPT.mkdir(parents=True, exist_ok=True)
            (KEPT / f"{n}.jsonl").write_text("".join(json.dumps({k: v for k, v in g.items() if v}, ensure_ascii=False) + "\n" for g in good), encoding="utf-8")
            kept += len(good)
    print("\n".join(problems[:60]))
    print(f"{len(names)} files, {total} good lines, {len(problems)} problems" + (f", {kept} kept" if kept else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

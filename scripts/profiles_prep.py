"""The input files the profile writers read (PROFILE_BRIEF.md): .cache/profiles/in/<cc>-NNN.tsv, 60 employers each.

    python scripts/profiles_prep.py cn          # the employers of a country with no profile in profiles/ yet
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLS = ["id", "name", "full_name", "nature", "old_industry", "sub", "parent", "hq", "listed", "registered_business", "page"]
SIZE = 60


def cell(x: object, n: int) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


def main() -> int:
    cc = sys.argv[1]
    here = ROOT / ".cache" / "profiles" / "in"
    here.mkdir(parents=True, exist_ok=True)
    done = set()
    for f in (ROOT / "profiles").glob(f"{cc}-*.jsonl"):
        done |= {json.loads(x)["name"] for x in f.read_text(encoding="utf-8").splitlines() if x.strip()}
    pages = {}
    for f in (ROOT / ".cache" / "pages").glob("*.jsonl"):
        for x in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(x)
            pages[r["website"]] = " | ".join(v for v in (r.get("title"), r.get("desc"), r.get("said")) if v)
    fin = json.loads((ROOT / "data" / "finance.json").read_text(encoding="utf-8"))
    recs = [(i, r) for i, r in enumerate(json.loads((ROOT / "dist" / f"{cc}.json").read_text(encoding="utf-8"))) if r["name"] not in done]
    n = -(-len(recs) // SIZE)
    for old in here.glob(f"{cc}-*.tsv"):
        old.unlink()
    for b in range(n):
        lines = ["\t".join(COLS)]
        for i, r in recs[b * SIZE:(b + 1) * SIZE]:
            v = fin.get(f"{cc}:{r['name']}") or {}
            page = cell(pages.get(r.get("website") or ""), 200 if cc == "cn" else 240)
            lines.append("\t".join([f"{cc}-{i}", cell(r["name"], 80), cell(r.get("full_name"), 60), cell(r["nature"], 30), cell(r["industry"], 40),
                                    cell(r.get("sub"), 60), cell(r.get("parent"), 40), cell(r.get("hq"), 20), cell(r.get("listed"), 30),
                                    cell(v.get("business"), 90), page]))
        (here / f"{cc}-{b:03d}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{cc}: {len(recs)} employers in {n} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())

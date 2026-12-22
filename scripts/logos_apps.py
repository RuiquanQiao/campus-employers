"""The App Store icon of a Chinese employer's own app, for the large ones scripts/logos.py found no icon for. No AI.

    python scripts/logos_apps.py [--limit 160]

Banks, insurers and telecoms often refuse a visitor from abroad, but their app's icon is their logo. Only an app
called exactly what the employer is called counts (交通银行; 中国移动（手机营业厅） without its bracket), never one that
merely contains the name. Groups with the most subsidiaries lacking a logo are asked first, then listed employers:
Apple's search answers about twenty questions a minute. Written to .cache/logos/fetch-apps.jsonl like a fetch.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request

from logos import ROOT, WORK, get


def bare(s: str) -> str:
    return re.sub(r"[（(].*?[)）]|\s", "", s).split("-")[0].casefold()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=160)
    a = ap.parse_args()
    chosen = json.loads((ROOT / "dist" / "logos.json").read_text(encoding="utf-8"))
    recs = json.loads((ROOT / "dist" / "cn.json").read_text(encoding="utf-8"))
    lacking = [r for r in recs if r.get("website") and r["website"] not in chosen]
    arms = collections.Counter(r.get("parent") for r in recs if r.get("website") not in chosen)
    weight = lambda r: max(arms.get(n, 0) for n in [r["name"], r.get("full_name"), *(r.get("aliases") or [])] if n)  # noqa: E731
    lacking.sort(key=lambda r: (-weight(r), r.get("nature") != "cn.state_finance", not r.get("listed")))
    log = WORK / "fetch-apps.jsonl"
    done = {json.loads(x)["website"] for x in log.read_text(encoding="utf-8").splitlines()} if log.exists() else set()
    got = 0
    with log.open("a", encoding="utf-8") as f:
        for r in [r for r in lacking if r["website"] not in done][: a.limit]:
            names = {bare(n) for n in [r["name"], *(r.get("aliases") or [])] if n}
            pics = []
            try:
                q = urllib.parse.urlencode({"term": r["name"], "country": "cn", "entity": "software", "limit": 5})
                with urllib.request.urlopen("https://itunes.apple.com/search?" + q, timeout=15) as resp:
                    app = next((x for x in json.load(resp)["results"] if bare(x["trackName"]) in names), None)
                if app:
                    _, data, ctype = get(app["artworkUrl512"], "image/*", 2_000_001)
                    sha = hashlib.sha1(data).hexdigest()
                    (WORK / "raw" / sha).write_bytes(data)
                    pics = [{"url": app["artworkUrl512"], "sha": sha, "type": ctype.split(";")[0]}]
            except (OSError, ValueError, KeyError) as e:
                print(f"{r['name']}: {e}")
                time.sleep(20)
                continue   # asked again by the next run
            got += bool(pics)
            f.write(json.dumps({"website": r["website"], "page": "app store", "pictures": pics}, ensure_ascii=False) + "\n")
            f.flush()
            time.sleep(3)
    print(f"{got} logos from apps")
    return 0


if __name__ == "__main__":
    sys.exit(main())

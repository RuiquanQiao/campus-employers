"""The logo Wikidata names for an employer whose own site gave none (its file is on Wikimedia Commons). No AI.

    python scripts/logos_wikidata.py

Items are the ones scripts/wiki.py matched (.cache/wiki/<cc>.json). A small mark (P8972) comes before the full logo
(P154); one with an end date is an old one. Written to .cache/logos/fetch-wikidata.jsonl like a fetch, under the
employer's homepage, or its item's page when it has none; scripts/logos_pick.py then judges it as any other.
One request at a time, a second apart. It carries on where it stopped.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from logos import ROOT, WORK, raster_size, sniff
from wiki import CACHE, UA, chunks, get


def lacking() -> dict[str, str]:
    """page the logo is filed under -> item, for every employer with no logo of its own."""
    f = ROOT / "dist" / "logos.json"
    have = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    out = {}
    for f in sorted(CACHE.glob("??.json")):
        recs: dict[str, dict] = {}
        for r in json.loads((ROOT / "dist" / f"{f.stem}.json").read_text(encoding="utf-8")):
            for n in [r["name"], *(r.get("aliases") or [])]:
                recs.setdefault(n, r)
        for name, w in json.loads(f.read_text(encoding="utf-8")).items():
            r = recs.get(name)
            if r and r.get("website") not in have and r.get("campus_site") not in have:
                out.setdefault(r.get("website") or f"https://www.wikidata.org/wiki/{w['item']}", w["item"])
    return out


def files(items: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in chunks(items, 50):
        for q, e in (get("www.wikidata.org", action="wbgetentities", ids="|".join(part), props="claims").get("entities") or {}).items():
            for p in ("P8972", "P154"):
                live = [c for c in (e.get("claims") or {}).get(p) or [] if c["rank"] != "deprecated" and "P582" not in (c.get("qualifiers") or {})]
                since = lambda c: str(((c.get("qualifiers") or {}).get("P580") or [{}])[0].get("datavalue", {}).get("value", {}).get("time", ""))  # noqa: E731
                live.sort(key=lambda c: (c["rank"] == "preferred", since(c)), reverse=True)
                out.setdefault(q, []).extend(v for c in live[:1] if (v := c["mainsnak"].get("datavalue", {}).get("value")))
    return out


def picture(name: str) -> tuple[str, bytes, str]:
    u = "https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(name.replace(" ", "_")) + "?width=250"
    for n in range(5):
        time.sleep(1)
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=40) as r:
                return u, r.read(3_000_000), r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            if e.code != 429:
                break
            wait = e.headers.get("Retry-After") or ""
            time.sleep((int(wait) if wait.isdigit() else 10 * (n + 1)) + 1)
        except OSError:
            time.sleep(3)
    return u, b"", ""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    out = WORK / "fetch-wikidata.jsonl"
    done = {json.loads(x)["website"] for x in out.read_text(encoding="utf-8").splitlines()} if out.exists() else set()
    todo = {u: q for u, q in lacking().items() if u not in done}
    marks = files(sorted(set(todo.values())))
    print(f"{len(todo)} without a logo, {sum(bool(marks.get(q)) for q in todo.values())} have one on Wikidata", flush=True)
    got = 0
    with out.open("a", encoding="utf-8", newline="\n") as f:
        for u, q in todo.items():
            pics = []
            for name in marks.get(q) or []:
                at, data, ctype = picture(name)
                ctype = sniff(data, ctype.split(";")[0].strip().lower())
                size = raster_size(data, ctype)
                if not data or not ctype.startswith("image/") or (size and min(size) < 32):
                    continue
                sha = hashlib.sha1(data).hexdigest()
                (WORK / "raw" / sha).write_bytes(data)
                pics.append({"url": at, "sha": sha, "type": ctype})
            got += bool(pics)
            f.write(json.dumps({"website": u, "page": "wikidata", "pictures": pics}, ensure_ascii=False) + "\n")
            f.flush()
    print(f"{got} pictures")
    return 0


if __name__ == "__main__":
    sys.exit(main())

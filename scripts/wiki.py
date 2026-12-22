"""What Wikipedia and Wikidata say of each employer, to check the introductions against and to complete its figures.

    python scripts/wiki.py fetch [cc ...]     # .cache/wiki/<cc>.json: the article (title, lead) and the item of each row
    python scripts/wiki.py facts              # data/wikidata.json: figures and founding years (Wikidata is CC0)

An article is looked up by the row's own names (never searched for), and taken only when it is surely this employer:
its item's website is on the employer's domain, or its title is the registered name and its country the row's.
Aliases of a subsidiary are not looked up: they are often its parent's brand.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache" / "wiki"
UA = "campus-employers/1.0 (open employer directory; data check)"
WIKIS = {"cn": ["zh", "en"], "hk": ["en", "zh"], "jp": ["ja", "en"], "de": ["de", "en"]}
COUNTRY = {"cn": {"Q148"}, "hk": {"Q8646", "Q148"}, "jp": {"Q17"}, "de": {"Q183"}, "au": {"Q408"}, "gb": {"Q145"}, "us": {"Q30"}, "sg": {"Q334"}}
MONEY = {"Q25224": "GBP", "Q4917": "USD", "Q4916": "EUR", "Q8146": "JPY", "Q259502": "AUD", "Q39099": "CNY", "Q31015": "HKD", "Q190951": "SGD"}
TWO = {"com", "co", "org", "net", "edu", "gov", "ac", "or", "go", "ne", "nhs", "ltd", "plc"}


def domain(url: str) -> str:
    host = (urlsplit(url if "//" in url else "//" + url).hostname or "").lower().removeprefix("www.")
    p = host.split(".")
    return ".".join(p[-3:] if len(p) > 2 and p[-2] in TWO and len(p[-1]) == 2 else p[-2:])


def get(host: str, **q) -> dict:
    """One request at a time, a second apart, and as long a wait as the site asks for (429, Retry-After)."""
    body = urllib.parse.urlencode({"format": "json", "formatversion": 2, **q}).encode()
    for n in range(8):
        time.sleep(1)
        try:
            req = urllib.request.Request(f"https://{host}/w/api.php", data=body, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                d = json.loads(gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw)
            if not d.get("error"):
                return d
            print("  ", host, str(d["error"])[:120], flush=True)
        except urllib.error.HTTPError as e:
            wait = e.headers.get("Retry-After") or ""
            time.sleep((int(wait) if wait.isdigit() else 5 * (n + 1)) + 1)
        except OSError:
            time.sleep(3 * (n + 1))
    print("  given up:", host, str(q)[:100], flush=True)
    return {}


def chunks(xs: list, n: int) -> list[list]:
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def titles(wiki: str, names: list[str]) -> dict[str, tuple[str, str]]:
    """name -> (article title, item), redirects followed; a disambiguation page is none."""
    out: dict[str, tuple[str, str]] = {}

    def one(part: list[str]) -> None:
        q = get(f"{wiki}.wikipedia.org", action="query", titles="|".join(part), redirects=1, prop="pageprops",
                ppprop="wikibase_item|disambiguation", **({"converttitles": 1} if wiki == "zh" else {})).get("query") or {}
        step = {x["from"]: x["to"] for k in ("normalized", "converted", "redirects") for x in q.get(k) or []}
        page = {p["title"]: p.get("pageprops") or {} for p in q.get("pages") or [] if not p.get("missing") and not p.get("invalid")}
        for n in part:
            t = n
            for _ in range(4):
                t = step.get(t, t)
            pp = page.get(t)
            if pp and pp.get("wikibase_item") and "disambiguation" not in pp:
                out[n] = (t, pp["wikibase_item"])
    for part in chunks(sorted(set(names)), 50):
        one(part)
    return out


FIGURES = {"P1128": "employees", "P2139": "revenue", "P2295": "profit", "P2403": "assets"}


def value(c: dict):
    s = c.get("mainsnak") or {}
    return (s.get("datavalue") or {}).get("value") if s.get("snaktype") == "value" else None


def items(ids: list[str]) -> dict[str, dict]:
    """item -> {"P856": [websites], "P17": [countries], "founded": [years], "figures": [{of, value, unit, at}]}"""
    out: dict[str, dict] = {}

    def one(part: list[str]) -> None:
        for q, e in (get("www.wikidata.org", action="wbgetentities", ids="|".join(part), props="claims").get("entities") or {}).items():
            c = {k: [x for x in v if x.get("rank") != "deprecated"] for k, v in (e.get("claims") or {}).items() if k in FIGURES or k in ("P856", "P17", "P571")}
            it = {"P856": [v for v in map(value, c.get("P856", [])) if isinstance(v, str)],
                  "P17": [v["id"] for v in map(value, c.get("P17", [])) if isinstance(v, dict) and v.get("id")],
                  "founded": [int(v["time"][1:5]) for v in map(value, c.get("P571", [])) if isinstance(v, dict) and v.get("precision", 0) >= 9],
                  "figures": []}
            for k, name in FIGURES.items():
                for x in c.get(k, []):
                    v, at = value(x), ((x.get("qualifiers") or {}).get("P585") or [{}])[0]
                    when = ((at.get("datavalue") or {}).get("value") or {}).get("time", "")[1:11]
                    if isinstance(v, dict) and when >= "2021":
                        it["figures"].append({"of": name, "value": float(v["amount"]), "unit": v["unit"].rsplit("/", 1)[-1], "at": when})
            out[q] = it
    for part in chunks(sorted(set(ids)), 40):
        one(part)
    return out


def leads(wiki: str, ts: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}

    def one(part: list[str]) -> None:
        q = get(f"{wiki}.wikipedia.org", action="query", titles="|".join(part), prop="extracts", exintro=1, explaintext=1,
                exlimit=20, exchars=700, **({"variant": "zh-cn"} if wiki == "zh" else {})).get("query") or {}
        for p in q.get("pages") or []:
            if p.get("extract"):
                out[p["title"]] = re.sub(r"\s+", " ", p["extract"]).strip()
    for part in chunks(sorted(set(ts)), 20):
        one(part)
    return out


def fetch(cc: str) -> None:
    recs = json.loads((ROOT / "dist" / f"{cc}.json").read_text(encoding="utf-8"))
    recs = recs if isinstance(recs, list) else recs["employers"]
    names = {}
    for r in recs:
        xs = [r["name"], r.get("full_name") or ""] + ([] if r.get("parent") else list(r.get("aliases") or []))
        names[r["name"]] = [x.strip() for x in dict.fromkeys(xs) if x and 2 <= len(x.strip()) <= 120 and not re.search(r"[|#<>\[\]{}]", x)]
    found: dict[str, dict] = {}
    for wiki in WIKIS.get(cc, ["en"]):
        left = [r for r in recs if r["name"] not in found]
        got = titles(wiki, [n for r in left for n in names[r["name"]]])
        its = items([q for _, q in got.values()])
        for r in left:
            home = {domain(u) for u in (r.get("website"), r.get("campus_site")) if u} - {""}
            for n in names[r["name"]]:
                if n not in got:
                    continue
                title, q = got[n]
                it = its.get(q) or {}
                sites = {domain(u) for u in it.get("P856") or []}
                land = set(it.get("P17") or [])
                why = "site" if home & sites else "name" if n == r.get("full_name") and land & COUNTRY[cc] and len(n) > 4 else ""
                if why:
                    found[r["name"]] = {"wiki": wiki, "title": title, "item": q, "by": why, "founded": it.get("founded") or [], "figures": it.get("figures") or []}
                    break
        ls = leads(wiki, [f["title"] for f in found.values() if f["wiki"] == wiki])
        for f in found.values():
            if f["wiki"] == wiki:
                f["lead"] = ls.get(f["title"], "")
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{cc}.json").write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    print(f"{cc}: {len(recs)} employers, {len(found)} with their article, {sum(f['by'] == 'site' for f in found.values())} by website", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        for cc in sys.argv[2:] or list(COUNTRY):
            fetch(cc)

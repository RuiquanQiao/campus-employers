"""Write the showcase page's data: docs/data/<country>.json and docs/data/index.json, from dist/<country>.json.

    python scripts/validate.py --merge && python scripts/build_site.py

Each employer becomes a short list of the fields the page shows (the order is FIELDS below); working fields
(sources, checked, site_candidates) are left out. index.json lists the countries with their counts.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]
from logos import groups  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIELDS = ["name", "full_name", "aliases", "nature", "industry", "sub", "parent", "hq", "cities", "listed", "scale",
          "website", "campus_site", "system", "hires", "roles", "notes", "logo", "industries", "business", "intro", "facts"]
ORDER = ["cn", "au", "nz", "sg", "hk", "gb", "us", "ca", "jp", "kr", "de", "fr", "nl", "it"]


LISTS = ("aliases", "cities", "hires", "roles", "industries")
OWNERS = {"央企", "地方国企"}   # who owns an employer, not what it does: `nature` says it


def profiles(cc: str) -> dict[str, dict]:
    """profiles/<cc>-NNN.jsonl (PROFILE_BRIEF.md), by the employer's name."""
    out = {}
    for f in sorted((ROOT / "profiles").glob(f"{cc}-*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                p = json.loads(line)
                out[p["name"]] = p
    return out


def published() -> dict[str, dict]:
    """data/figures.tsv (scripts/figures.py): figures read in a published list or an encyclopedia. `src` gives each its
    own period and page: {"revenue": ["2025", "https://…"]}."""
    out: dict[str, dict] = {}
    f = ROOT / "data" / "figures.tsv"
    for line in f.read_text(encoding="utf-8").splitlines()[1:] if f.exists() else ():
        cc, name, field, value, cur, period, src = line.split("\t")
        r = out.setdefault(f"{cc}:{name}", {"src": {}})
        if field == "valuation":
            r["valuation_currency"] = cur
        elif field in ("revenue", "profit", "assets"):
            if r.setdefault("currency", cur) != cur:
                continue   # one currency for the year's figures
        r[field], r["src"][field] = (value if field == "funding" else int(value)), [period, src]
    return out


def figures(f: dict, w: dict, p: dict) -> dict:
    """A listed company's own report first; else each figure from a published list, or from Wikidata where no list has it."""
    out = {k: v for k, v in f.items() if k not in ("business", "controller", "founded")}
    if any(f.get(k) for k in ("revenue", "employees", "assets")):
        return out
    if len(w.keys() - {"item", "founded", "registered"}) > 0:
        out.update({k: v for k, v in w.items() if k not in ("founded", "registered")})
    if f.get("cap"):
        p = {k: v for k, v in p.items() if not k.startswith("valuation") and k != "funding"}   # those are an unlisted company's
    money = {k for k in ("revenue", "profit", "assets") if p.get(k) is not None}
    if money and out.get("currency") not in (None, p["currency"]):
        for k in ("revenue", "profit", "assets"):
            out.pop(k, None)
    src = {k: v for k, v in (p.get("src") or {}).items() if k in p}
    out.update({k: v for k, v in p.items() if k != "src"}, **({"src": src} if src else {}))
    if not {"revenue", "employees", "assets", "profit"} & (out.keys() - src.keys()):
        out.pop("item", None)   # nothing left that Wikidata said
        out.pop("period", None)
    return out


def enrich(recs: list[dict], cc: str, fin: dict[str, dict], wd: dict[str, dict], pub: dict[str, dict], names: dict[str, tuple[str, str]]) -> None:
    """What each employer does and how strong it is: its profile, and the figures of data/finance.json (scripts/finance.py)
    or, for an employer not listed, of data/figures.tsv and data/wikidata.json (`item` is then their source).
    `industry` keeps a readable name, for readers that know only it: the main industry, never an ownership."""
    ps = profiles(cc)
    for r in recs:
        p, f = ps.get(r["name"]) or {}, fin.get(f"{cc}:{r['name']}") or {}
        r["industries"], r["business"], r["intro"] = p.get("industries") or [], p.get("business") or "", p.get("intro") or ""
        if r["industries"]:
            r["industry"] = names[r["industries"][0]][0 if cc == "cn" else 1]
        elif r["industry"] in OWNERS:
            r["industry"] = ""
        w = wd.get(f"{cc}:{r['name']}") or {}
        facts = {k: v for k, v in figures(f, w, pub.get(f"{cc}:{r['name']}") or {}).items() if v not in ("", None)}
        year = p.get("founded") or (f.get("founded") if not f.get("group") else None) or w.get("founded") or w.get("registered")   # the business's, before the legal entity's
        if year:
            facts["founded"] = year
        if p.get("standing"):
            facts["standing"] = p["standing"]
        r["facts"] = facts


def group_logos(recs: list[dict], marks: dict[str, str]) -> int:
    """A subsidiary with no logo of its own takes its group's (国网江苏电力 shows 国家电网's mark), when the group is in the
    same list under exactly the name `parent` gives, or one of that employer's other names. Up to three levels.
    `marks`: the groups whose mark was chosen by eye (data/logos-groups.tsv)."""
    by: dict[str, dict] = {}
    for f in ("aliases", "full_name", "name"):   # a name wins over another employer's alias
        for r in recs:
            for n in r.get(f) or [] if f == "aliases" else [r.get(f)]:
                if n:
                    by[n.strip().casefold()] = r
    took = 0
    for r in recs:
        mark = marks.get(r["name"]) or marks.get(r.get("parent") or "")
        if mark and not r["logo"]:
            r["logo"], took = mark, took + 1
    for _ in range(3):
        for r in recs:
            up = by.get(str(r.get("parent") or "").strip().casefold())
            if not r["logo"] and up is not None and up is not r and up["logo"]:
                r["logo"], took = up["logo"], took + 1
    return took


def abroad(recs: list[dict], world: dict[str, str]) -> int:
    """A foreign group's company with no logo takes the group's, listed in another country (丰田汽车金融（中国） shows
    Toyota's): by the name `parent` gives, or by its own name without the country."""
    took = 0
    for r in recs:
        if r["logo"]:
            continue
        own = re.sub(r"[（(]?(中国|大中华区|China|Australia|Singapore|Hong Kong|Japan|Germany|UK|US|Canada|New Zealand|France|Netherlands|Nederland|Italy|Italia|Korea)[)）]?$", "", r["name"]).strip()
        ups = [r.get("parent") or "", own if own != r["name"] and not re.search("University|College|大学", own) and not str(r.get("nature")).endswith("nonprofit") else ""]
        for n in ups:
            mark = world.get(n.strip().casefold()) if len(n.strip()) > 2 or re.search(r"[\u4e00-\u9fff]{2}", n) else ""
            if mark:
                r["logo"], took = mark, took + 1
                break
    return took


def main() -> int:
    out = ROOT / "docs" / "data"
    out.mkdir(parents=True, exist_ok=True)
    countries = []
    f = ROOT / "dist" / "logos.json"   # scripts/logos_pick.py: homepage -> its picture in docs/logos/
    logos = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    fin = json.loads((ROOT / "data" / "finance.json").read_text(encoding="utf-8"))
    cf = ROOT / "data" / "caps.json"   # scripts/caps.py: the market values, later than the yearly reports' and for more exchanges
    for k, v in (json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}).items():
        fin[k] = {**(fin.get(k) or {}), **v}
    wf = ROOT / "data" / "wikidata.json"
    wd = json.loads(wf.read_text(encoding="utf-8")) if wf.exists() else {}
    bf = ROOT / "data" / "baike.json"   # scripts/logos_baike.py founded: the registered company's year, the last resort
    for k, year in (json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else {}).items():
        wd[k] = {**(wd.get(k) or {}), "registered": year}
    names = {x[0]: (x[1], x[2]) for x in (y.split("\t") for y in (ROOT / "data" / "industries.tsv").read_text(encoding="utf-8").splitlines())
             if len(x) == 4 and not x[0].startswith("#")}
    pub = published()
    marks = {g: logos[page] for g, page in groups() if page in logos}
    lists, world = {}, {}
    for f in sorted((ROOT / "dist").glob("*.json"), key=lambda p: (ORDER.index(p.stem) if p.stem in ORDER else 99, p.stem)):
        if len(f.stem) != 2:
            continue
        recs = lists[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        for r in recs:
            item = (wd.get(f"{f.stem}:{r['name']}") or {}).get("item")
            r["logo"] = (logos.get(r.get("website") or "") or logos.get(r.get("campus_site") or "")
                         or logos.get(f"https://www.wikidata.org/wiki/{item}")
                         or logos.get("https://baike.baidu.com/item/" + urllib.parse.quote(r["name"]), ""))
        group_logos(recs, marks)
    for field in ("aliases", "full_name", "name"):   # a name wins over another employer's alias
        for recs in lists.values():
            for r in recs:
                for n in r.get(field) or [] if field == "aliases" else [r.get(field)]:
                    if n and r["logo"]:
                        world[n.strip().casefold()] = r["logo"]
    for cc, recs in lists.items():
        if abroad(recs, world):
            group_logos(recs, marks)   # and its own companies after it
        enrich(recs, cc, fin, wd, pub, names)
        rows = [[r.get(k) or ([] if k in LISTS else {} if k == "facts" else "") for k in FIELDS]
                for r in recs]
        body = json.dumps({"fields": FIELDS, "rows": rows}, ensure_ascii=False, separators=(",", ":"))
        (out / f"{cc}.json").write_text(body, encoding="utf-8")
        countries.append({"code": cc, "employers": len(recs),
                          "careers": sum(bool(r.get("campus_site")) for r in recs),
                          "system": sum(bool(r.get("system")) for r in recs),
                          "logos": sum(bool(r["logo"]) for r in recs),
                          "intros": sum(bool(r["intro"]) for r in recs),
                          "sha": hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]})
        print(f"{cc}: {len(recs)} employers")
    # "version" is the build time, so a copy built later the same day is still told apart; "sha" lets a reader
    # download only the countries whose file changed.
    index = {"updated": time.strftime("%Y-%m-%d"), "version": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "countries": countries, "industries": {k: list(v) for k, v in names.items() if not k.startswith("#")}}
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

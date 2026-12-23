"""Try the addresses an employer's careers site usually has, and keep the ones that name it. No AI, no search.

    python scripts/guess_careers.py [--limit 200]     # looks; writes dist/guess-careers.tsv (goes on where it stopped)
    python scripts/guess_careers.py --apply           # puts what was found into data/cn/*.jsonl

For an employer in mainland China with a homepage and no careers site, the label of its domain (www.sany.com.cn ->
sany) is tried as a tenant of the recruiting systems (sany.zhiye.com, sany.hotjob.cn, sany.jobs.feishu.cn), and the
usual names under its own domain (job., hr., zhaopin., campus., careers. …). A tenant's page must name the employer; a page under
its own domain must also speak of recruiting and not be the homepage again. Unknown tenants answer 404.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import html
import json
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from find_sites import system_of  # noqa: E402
from verify_sites import GONE, fetch, names  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "guess-careers.tsv"
TENANTS = ("zhiye.com", "hotjob.cn", "jobs.feishu.cn")
SUBS = ("job", "jobs", "hr", "zhaopin", "campus", "career", "careers", "talent", "recruit", "join", "xiaozhao", "rczp", "zp")
RECRUIT = re.compile(r"招聘|职位|岗位|应聘|人才|careers?\b|jobs?\b", re.I)
TWO = {"com", "net", "org", "gov", "edu", "ac"}


def parts(url: str) -> tuple[str, str]:
    """(its own domain, that domain's label): https://www.sany.com.cn -> (sany.com.cn, sany)"""
    p = (urlsplit(url).hostname or "").lower().split(".")
    n = 3 if len(p) > 2 and p[-1] == "cn" and p[-2] in TWO else 2
    return ".".join(p[-n:]), p[-n] if len(p) >= n else ""


def resolves(host: str) -> str:
    try:
        return socket.gethostbyname(host)
    except OSError:
        return ""


def look(rec: dict) -> tuple[str, str, str]:
    """(address, system, why)"""
    dom, label = parts(rec["website"])
    if len(label) < 3 or label in ("com", "www"):
        return "", "", ""
    wanted = [n.casefold() for n in names(rec) if len(n) >= (2 if re.search(r"[\u4e00-\u9fff]", n) else 4)]
    for t in TENANTS:
        status, final, text = fetch(f"https://{label}.{t}", 15)
        low = html.unescape(text).casefold()
        if status == 200 and "/404" not in final and not GONE.search(low[:5000]) and (hit := next((n for n in wanted if n in low), "")):
            return f"https://{label}.{t}", system_of(final) or system_of(f"https://x.{t}"), f"names {hit}"
    if resolves("zz9q-none." + dom):   # every name under it answers: they say nothing
        return "", "", "wildcard"
    for s in SUBS:
        if not resolves(f"{s}.{dom}"):
            continue
        for scheme in ("https", "http"):
            status, final, text = fetch(f"{scheme}://{s}.{dom}", 12)
            if status != 200:
                continue
            low = html.unescape(text).casefold()
            host = (urlsplit(final).hostname or "").removeprefix("www.")
            title = " ".join(re.findall(r"<title[^>]*>(.*?)</title>", low, re.S))
            named = next((n for n in wanted if n in low), "")
            if host != dom and not GONE.search(low[:5000]) and (RECRUIT.search(title) or (named and RECRUIT.search(low))) and (named or host.endswith(dom)):
                return final if len(final) < 120 and not re.search(r"login|\?", final) else f"{scheme}://{s}.{dom}", system_of(final), f"names {named}" if named else "its own domain"
            break
    return "", "", ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    done = {}
    for x in OUT.read_text(encoding="utf-8").splitlines() if OUT.exists() else []:
        c = x.split("\t")
        done[c[0]] = c
    files = sorted((ROOT / "data" / "cn").glob("*.jsonl"))
    data = {f: [json.loads(x) for x in f.read_text(encoding="utf-8-sig").splitlines() if x.strip()] for f in files}
    if a.apply:
        n = 0
        for f, recs in data.items():
            for r in recs:
                c = done.get(r["name"])
                if c and len(c) > 3 and c[2] and not r.get("campus_site") and c[1] == r.get("website"):
                    r.update(campus_site=c[2], system=c[3] or r.get("system") or "", checked=time.strftime("%Y-%m"), site_candidates=[])
                    r["sources"] = list(dict.fromkeys([*(r.get("sources") or []), c[2]]))
                    n += 1
            f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
        print(n, "careers sites added")
        return 0
    work = list({r["name"]: r for recs in data.values() for r in recs if r.get("website") and not r.get("campus_site") and r["name"] not in done}.values())
    work = work[:a.limit or None]
    print(len(work), "employers to try", flush=True)
    found = 0
    with cf.ThreadPoolExecutor(32) as ex, OUT.open("a", encoding="utf-8", newline="\n") as out:
        jobs = {ex.submit(look, r): r for r in work}
        for i, j in enumerate(cf.as_completed(jobs), 1):
            r = jobs[j]
            try:
                url, system, why = j.result()
            except Exception as e:   # one odd site must not stop the rest
                url, system, why = "", "", type(e).__name__
            found += bool(url)
            out.write("\t".join([r["name"], r["website"], url, system, why]) + "\n")
            out.flush()
            if i % 200 == 0:
                print(f"  {i}/{len(work)}, {found} found", flush=True)
    print(found, "found of", len(work))
    return 0


if __name__ == "__main__":
    sys.exit(main())

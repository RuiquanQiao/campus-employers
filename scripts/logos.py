"""Fetch every employer's logo candidates from its own homepage. No AI, no search.

    python scripts/logos.py fetch --shard 0/6 [--limit 60] [--retry]

Each distinct `website` is opened once (a group's arms share it). Its candidates, best first: the icons the page
declares, /favicon.ico, a picture on the page called "logo", then the icon Google's favicon service keeps for the
domain (for sites that refuse a script or answer only inside their own country). Up to four pictures are kept in
.cache/logos/raw/; scripts/logos_pick.py draws them, passes over blank, tiny and generic ones, and writes the one kept.

Shards split the homepages by domain, so they can run side by side and no site is asked by two at once. Each writes
.cache/logos/fetch-<n>of<total>.jsonl as it goes and carries on from there when it is run again; `--retry` asks the ones
that didn't answer once more. The page must not be a hijacked one (gambling, pirated video): several lapsed Chinese
company domains are.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import hashlib
import html
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT.parent / "resume-studio")]
try:
    from jobhunt.logos import candidates, is_vendor, raster_size, sniff  # noqa: E402
except ModuleNotFoundError:   # only fetching needs Resume Studio beside this repo; building the site does not
    pass
from verify_sites import CTX, LOOSE, UA, decode, names  # noqa: E402

WORK = ROOT / ".cache" / "logos"
HIJACKED = re.compile(r"博彩|棋牌|真人娱乐|娱乐城|体育投注|彩票平台|短剧|成人视频|色情|无码|黄色|av在线|casino|slot gacor|porn", re.I)
KEEP = 4


def domain(url: str) -> str:
    """The registrable domain, near enough: example.co.uk, example.com.cn, example.com."""
    parts = (urllib.parse.urlsplit(url).hostname or "").lower().split(".")
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in {"com", "co", "org", "net", "gov", "edu", "ac", "or", "go", "ne", "nhs"} else 2
    return ".".join(parts[-n:])


def get(url: str, accept: str, limit: int, timeout: float = 10) -> tuple[str, bytes, str]:
    url = urllib.parse.quote(url.strip(), safe=":/?#[]@!$&'()*+,;=%~")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6"})
    for ctx in (CTX, LOOSE):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.geturl(), r.read(limit), r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError as e:
            if ctx is CTX and isinstance(e.reason, ssl.SSLError):   # an incomplete chain: common on state-owned sites
                continue
            raise
    raise OSError("no answer")


def page_logos(base: str, text: str) -> list[str]:
    """Pictures on the page called "logo" (their address, class, id or alt), the first three."""
    out = []
    for tag in re.findall(r"<img\b[^>]{0,1500}>", text[:300_000], re.I):
        src = re.search(r"""\s(?:data-src|src)\s*=\s*["']?([^"'\s>]+)""", tag, re.I)
        if src and re.search("logo", tag, re.I) and not src.group(1).startswith("data:"):
            out.append(urllib.parse.urljoin(base, html.unescape(src.group(1))))
    return list(dict.fromkeys(u for u in out if u.startswith("http")))[:3]


def one(url: str, recs: list[dict]) -> dict:
    out: dict = {"website": url, "page": "", "pictures": []}
    final, text = url, ""
    try:
        final, raw, ctype = get(url, "text/html", 600_000)
        m = re.search(r"charset=([\w-]+)", ctype)
        text = decode(raw, m.group(1) if m else "")
        out["page"] = "ok"
    except Exception as e:  # noqa: BLE001  (a site can fail in any way: it is written down and the next one asked)
        out["page"] = f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else "no answer"
    low = html.unescape(text).casefold()
    out["named"] = any(n.casefold() in low for r in recs for n in names(r))
    if text and not out["named"] and HIJACKED.search(low):
        return {**out, "page": "hijacked"}
    tries = [] if out["page"] == "no answer" or is_vendor(final) else [*candidates(final, text)[:5], *page_logos(final, text)]
    tries.append(f"https://www.google.com/s2/favicons?domain={urllib.parse.urlsplit(url).hostname}&sz=128")
    seen = set()
    for u in tries:
        if len(out["pictures"]) >= KEEP or ("google.com/s2" in u and len(out["pictures"]) >= 2):
            break
        try:
            _, data, ctype = get(u, "image/*", 2_000_001, timeout=8)
        except Exception:  # noqa: BLE001
            continue
        ctype = sniff(data, ctype.split(";")[0].strip().lower())
        size = raster_size(data, ctype)
        sha = hashlib.sha1(data).hexdigest()
        if not data or len(data) > 2_000_000 or not ctype.startswith("image/") or sha in seen or (size and min(size) < 32):
            continue
        seen.add(sha)
        (WORK / "raw" / sha).write_bytes(data)
        out["pictures"].append({"url": u, "sha": sha, "type": ctype})
    return out


def groups() -> list[list[str]]:
    """data/logos-groups.tsv: [group, page], or ["-", page] for a page whose picture is no logo."""
    f = ROOT / "data" / "logos-groups.tsv"
    return [x.split("\t") for x in f.read_text(encoding="utf-8").splitlines() if "\t" in x and not x.startswith("#")]


def employers() -> dict[str, list[dict]]:
    """Every homepage in dist/<cc>.json, with the employers that give it."""
    by: dict[str, list[dict]] = {}
    for f in sorted((ROOT / "dist").glob("??.json")):
        for r in json.loads(f.read_text(encoding="utf-8")):
            if r.get("website"):
                by.setdefault(r["website"], []).append(r)
    for g, page in groups():   # a group's mark may be on a page no employer has as its homepage
        if g != "-":
            by.setdefault(page, []).append({"name": g})
    return by


def careers_sites() -> dict[str, list[dict]]:
    """For employers still without a logo: their careers site, when it is their own (no recruiting system is known
    behind it, and fewer than three employers are on its domain: else the icon is the system's)."""
    f = ROOT / "dist" / "logos.json"
    have = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    recs = [r for f in sorted((ROOT / "dist").glob("??.json")) for r in json.loads(f.read_text(encoding="utf-8"))]
    on = collections.Counter(domain(r["campus_site"]) for r in recs if r.get("campus_site"))
    by: dict[str, list[dict]] = {}
    for r in recs:
        u = r.get("campus_site")
        if u and r.get("website") not in have and not r.get("system") and on[domain(u)] < 3 and not is_vendor(u):
            by.setdefault(u, []).append(r)
    return by


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["fetch"])
    ap.add_argument("--shard", default="0/1", help="n/total")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--threads", type=int, default=32)
    ap.add_argument("--retry", action="store_true", help="ask again the homepages that gave no picture")
    ap.add_argument("--careers", action="store_true", help="the own careers sites of employers still without a logo")
    a = ap.parse_args()
    n, total = map(int, a.shard.split("/"))
    (WORK / "raw").mkdir(parents=True, exist_ok=True)
    log = WORK / f"fetch-{'careers-' if a.careers else ''}{n}of{total}.jsonl"
    done = {}
    if log.exists():
        for x in log.read_text(encoding="utf-8").splitlines():
            r = json.loads(x)
            done[r["website"]] = r
    work = [(u, rs) for u, rs in (careers_sites() if a.careers else employers()).items() if int(hashlib.sha1(domain(u).encode()).hexdigest(), 16) % total == n
            and (u not in done or (a.retry and not done[u]["pictures"]))]
    work = work[: a.limit or None]
    got = asked = 0
    with log.open("a", encoding="utf-8") as f, cf.ThreadPoolExecutor(a.threads) as pool:
        for fut in cf.as_completed([pool.submit(one, u, rs) for u, rs in work]):
            r = fut.result()
            asked += 1
            got += bool(r["pictures"])
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
    print(f"shard {a.shard}: {asked} homepages asked, {got} gave a picture")
    return 0


if __name__ == "__main__":
    sys.exit(main())

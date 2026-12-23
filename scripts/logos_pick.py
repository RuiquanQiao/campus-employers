"""Choose each employer's logo from what scripts/logos.py fetched, and write it small. No AI.

    python scripts/logos_pick.py [--workers 4]

Every candidate is drawn in chrome-headless-shell (it reads png, ico, svg, webp, jpg alike) and looked at as a person
would see it, on white at list size. Passed over: one that doesn't open, one nothing shows of (white on
transparent), a plain block of colour, one under 32 px, a long wordmark (over 2.6:1, unreadable in a square slot; the symbol
at its left is cut out when it has one),
and a generic one: the same picture on homepages of three or more unrelated domains (a site builder's or a server's
default icon, the Google service's globe). The first left is written to docs/logos/<sha1 of the picture, 12 hex>.webp,
at most 96 px, and dist/logos.json maps homepage -> file name. scripts/build_site.py gives each employer its `logo`.
Pictures no homepage uses any more are removed from docs/logos/.
"""
from __future__ import annotations

import argparse
import base64
import collections
import concurrent.futures as cf
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from logos import ROOT, WORK, domain, groups  # noqa: E402

# another company's mark on the page: a link to the employer's channel, a payment or a software badge
OTHERS = re.compile(r"youtube|yt[_-]|[_-]yt|facebook|twitter|instagram|linkedin|tiktok|wechat|weixin|weibo|adobe|baidu|/_layouts/|google-?play|app-?store|visa|paypal|iso-?\d", re.I)

DRAW = """async (items) => {
// the symbol at the left of a page-header logo (symbol, then the name in one or two lines): the first block of ink, about
// square, with a gap after it, and taller than every block of text that follows. A name with no symbol has first
// letters as tall as the rest, so it gives none.
const mark = (img, w, h) => {
  const H = 120, W = Math.round(w * H / h), cv = document.createElement("canvas"); cv.width = W; cv.height = H;
  const g = cv.getContext("2d", { willReadFrequently: true }); g.drawImage(img, 0, 0, W, H);
  const px = g.getImageData(0, 0, W, H).data;
  const ink = (x, y) => { const i = 4 * (y * W + x), a = px[i + 3] / 255; return Math.min(px[i], px[i + 1], px[i + 2]) * a + 255 * (1 - a) < 215; };
  const blocks = []; let cur = null, gap = 0;
  for (let x = 0; x < W; x++) {
    let top = -1, bottom = -1;
    for (let y = 0; y < H; y++) if (ink(x, y)) { if (top < 0) top = y; bottom = y; }
    if (top < 0) { if (cur && ++gap >= 5) { blocks.push(cur); cur = null; } continue; }
    if (!cur) cur = { l: x, r: x, t: top, b: bottom };
    cur.r = x; cur.t = Math.min(cur.t, top); cur.b = Math.max(cur.b, bottom); gap = 0;
  }
  if (cur) blocks.push(cur);
  if (blocks.length < 3) return null;
  const a = blocks[0], aw = a.r - a.l + 1, ah = a.b - a.t + 1, rest = Math.max(...blocks.slice(1).map((b) => b.b - b.t + 1));
  if (ah < 40 || aw / ah < 0.6 || aw / ah > 1.7 || rest > 0.88 * ah) return null;
  const k = h / H;
  return [a.l * k, a.t * k, aw * k, ah * k];
};
return Promise.all(items.map(async ({ sha, type, b64 }) => {
  try {
    const img = new Image();
    await new Promise((ok, no) => { img.onload = ok; img.onerror = no; setTimeout(no, 8000); img.src = `data:${type};base64,${b64}`; });
    const svg = type.startsWith("image/svg");
    const w = img.naturalWidth || (svg ? 96 : 0), h = img.naturalHeight || (svg ? 96 : 0);
    if (!w || !h) return { sha, why: "empty" };
    if (!svg && Math.min(w, h) < 32) return { sha, why: "tiny" };
    let from = img, sx = 0, sy = 0, sw = w, sh = h;
    const wide = Math.max(w / h, h / w) > 2.6;
    if (wide) {
      const m = w > h ? mark(img, w, h) : null;
      if (!m) return { sha, why: "wordmark" };
      [sx, sy, sw, sh] = m;
      if (!svg && Math.min(sw, sh) < 24) return { sha, why: "wordmark" };
      // cut from a drawing of it, not from the picture: an svg's own size and the one a cut is measured in can differ
      const z = svg ? 240 / h : 1;
      from = document.createElement("canvas"); from.width = Math.round(w * z); from.height = Math.round(h * z);
      from.getContext("2d").drawImage(img, 0, 0, from.width, from.height);
      [sx, sy, sw, sh] = [sx * z, sy * z, sw * z, sh * z];
    }
    const S = 96, k = svg && !wide ? S / Math.max(sw, sh) : Math.min(1, S / Math.max(sw, sh));
    const cv = document.createElement("canvas"); cv.width = Math.max(1, Math.round(sw * k)); cv.height = Math.max(1, Math.round(sh * k));
    const g = cv.getContext("2d", { willReadFrequently: true }); g.imageSmoothingQuality = "high"; g.drawImage(from, sx, sy, sw, sh, 0, 0, cv.width, cv.height);
    const px = g.getImageData(0, 0, cv.width, cv.height).data, n = px.length / 4, tones = new Map();
    let shows = 0, top = 0;
    for (let i = 0; i < px.length; i += 4) {
      const a = px[i + 3] / 255, r = 255 + (px[i] - 255) * a, gr = 255 + (px[i + 1] - 255) * a, b = 255 + (px[i + 2] - 255) * a;
      if (Math.min(r, gr, b) >= 235) continue;
      shows++; const t = (r >> 4) * 256 + (gr >> 4) * 16 + (b >> 4), c = (tones.get(t) || 0) + 1; tones.set(t, c); if (c > top) top = c;
    }
    if (shows < 0.015 * n) return { sha, why: "blank" };
    if (shows > 0.9 * n && top > 0.97 * shows) return { sha, why: "plain" };
    return { sha, cut: wide, webp: cv.toDataURL("image/webp", 0.86).split(",")[1] };
  } catch (e) { return { sha, why: "does not open" }; }
}));
}"""


def browser_path() -> str:
    found = sorted((Path.home() / ".cache/puppeteer/chrome-headless-shell").glob("*/*/chrome-headless-shell.exe"),
                   key=lambda p: [int(x) for x in p.parts[-3].split("-")[-1].split(".")])
    if not found:
        raise SystemExit("chrome-headless-shell is not installed (npx puppeteer browsers install chrome-headless-shell)")
    return str(found[-1])


def draw(todo: list[tuple[str, str]]) -> dict[str, dict]:
    from playwright.sync_api import sync_playwright
    out = {}
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=browser_path())
        try:
            # pictures come from strangers' sites: the page they are drawn in has no network
            page = b.new_context(offline=True).new_page()
            for i in range(0, len(todo), 40):
                items = [{"sha": s, "type": t, "b64": base64.b64encode((WORK / "raw" / s).read_bytes()).decode()} for s, t in todo[i:i + 40]]
                for r in page.evaluate(DRAW, items):
                    out[r["sha"]] = r
        finally:
            b.close()
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    sites: dict[str, dict] = {}
    for f in sorted(WORK.glob("fetch-*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            old = sites.setdefault(r["website"], r)
            if old is not r:   # a retry, or another source (scripts/logos_wikidata.py): after what was found before
                old["pictures"] += r["pictures"]
    for g, page in groups():
        if g == "-":
            sites.pop(page, None)
    for u, r in sites.items():   # unless it is that company's own page
        r["pictures"] = [p for p in r["pictures"] if "google.com/s2" in p["url"] or not (m := OTHERS.search(p["url"].split("?")[0]))
                         or m.group(0).lower() in u.lower()]
    cache = WORK / "drawn.json"
    drawn = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    types = {p["sha"]: p["type"] for r in sites.values() for p in r["pictures"]}
    drawn = {s: d for s, d in drawn.items() if d.get("why") != "wordmark" and not d.get("cut")}   # its rules may have changed
    todo = [(s, t) for s, t in types.items() if s not in drawn]
    with cf.ProcessPoolExecutor(a.workers) as pool:
        for got in pool.map(draw, [todo[i::a.workers] for i in range(a.workers)]):
            drawn.update(got)
    cache.write_text(json.dumps(drawn), encoding="utf-8")
    # one brand has a domain per country (siemens.com, siemens.de): the same name before the suffix is one owner
    owners = collections.defaultdict(set)
    hosts = collections.defaultdict(set)   # where the picture itself was: several old domains of one firm lead to one
    own = {domain(u) for u in sites}
    for u, r in sites.items():
        for p in r["pictures"]:
            d = drawn[p["sha"]]
            if d.get("webp"):
                owners[d["webp"]].add(domain(u).split(".")[0])
                at = domain(u if "google.com/s2" in p["url"] else p["url"])
                hosts[d["webp"]].add(at.split(".")[0] if at in own else domain(u).split(".")[0])   # a CDN is no owner
    generic = {w for w, o in owners.items() if len(o) >= 3 and len(hosts[w]) >= 3}
    wrong = {x.split("\t")[0] for x in (ROOT / "data" / "logos-not.txt").read_text(encoding="utf-8").splitlines()}
    generic |= {w for w in owners if hashlib.sha1(base64.b64decode(w)).hexdigest()[:12] in wrong}   # judged by eye
    out = ROOT / "docs" / "logos"
    out.mkdir(parents=True, exist_ok=True)
    chosen, why = {}, collections.Counter()
    for u, r in sorted(sites.items()):
        good = next((drawn[p["sha"]]["webp"] for p in r["pictures"] if drawn[p["sha"]].get("webp") and drawn[p["sha"]]["webp"] not in generic), "")
        if not good:
            why["generic" if any(drawn[p["sha"]].get("webp") for p in r["pictures"]) else
                next((drawn[p["sha"]]["why"] for p in r["pictures"]), r["page"])] += 1
            continue
        data = base64.b64decode(good)
        name = hashlib.sha1(data).hexdigest()[:12] + ".webp"
        if not (out / name).exists():
            (out / name).write_bytes(data)
        chosen[u] = name
    for p in out.glob("*.webp"):
        if p.name not in set(chosen.values()):
            p.unlink()
    (ROOT / "dist" / "logos.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=0), encoding="utf-8")
    (WORK / "generic.json").write_text(json.dumps([[w, sorted(owners[w])] for w in generic]), encoding="utf-8")
    size = sum(p.stat().st_size for p in out.glob("*.webp"))
    print(f"{len(chosen)} of {len(sites)} homepages have a logo ({len(set(chosen.values()))} pictures, {size / 1e6:.1f} MB); "
          f"{len(generic)} generic pictures passed over; without one: {dict(why.most_common())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

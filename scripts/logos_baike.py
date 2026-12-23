"""What Baidu Baike's public card says of an employer in China: its picture (as a rule the logo), and fields such as the
year founded. No AI.

    python scripts/logos_baike.py cards       # every employer of cn and hk: .cache/baike/cards.jsonl
    python scripts/logos_baike.py pictures    # the picture of those with no logo: .cache/logos/fetch-baike.jsonl
    python scripts/logos_baike.py founded     # the years founded: data/baike.json
    python scripts/logos_baike.py sieve       # takes off the ones that are no logo

A card is taken only when it is about the employer: its title, or the company name in it, is one of the employer's own
names, and it describes an organisation. Four requests at a time. It carries on where it stopped.
Not a logo: Baike's own stand-in (the name over a pale violet skyline) and a photo (its edge has no one colour).
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import hashlib
import html
import json
import re
import sys
import threading
import time
import urllib.parse
import urllib.request

from logos import ROOT, WORK, raster_size, sniff

HOME = ROOT / ".cache" / "baike"
CARDS = HOME / "cards.jsonl"
API = "https://baike.baidu.com/api/openapi/BaikeLemmaCardApi?scope=103&format=json&appid=379020&bk_length=600&bk_key="
UA = {"User-Agent": "Mozilla/5.0 (compatible; open-employer-directory/1.0)"}
ORG = re.compile(r"公司|集团|企业|银行|医院|大学|学院|研究院|研究所|机构|单位|局|中心|委员会|基金|事务所|证券|保险|品牌|出版|报|台|厂|院|所|馆|协会|平台|政府|部门|组织|商|社")


def plain(s: object) -> str:
    s = re.sub(r"<[^>]+>", "", html.unescape(str(s or "")))
    return re.sub(r"[\s（）()·\-—,，.。]+", "", s).casefold()


def names_of(r: dict) -> list[str]:
    out = [str(n).strip() for n in [r.get("full_name"), r["name"], *(r.get("aliases") or [])] if n and len(str(n).strip()) > 1]
    if not r.get("full_name") and re.search(r"[\u4e00-\u9fff]", r["name"]) and not re.search(r"(公司|大学|学院|医院|局|院|所|中心|部)$", r["name"]):
        n = r["name"]   # an article is under the registered name
        out[1:1] = [n + "有限公司", n + "股份有限公司"] + ([] if n.endswith("集团") else [n + "集团有限公司"])
    return list(dict.fromkeys(out))


def fetch(url: str, limit: int = 3_000_000) -> tuple[bytes, str]:
    for wait in (0, 2, 6):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                return r.read(limit), r.headers.get("Content-Type") or ""
        except OSError:
            continue
    return b"", ""


def fields(card: dict) -> dict[str, str]:
    return {str(c.get("name")).strip(): re.sub(r"<[^>]+>", "", html.unescape("、".join(map(str, c.get("value") or [])))).strip() for c in card.get("card") or []}


def about(card: dict, r: dict) -> bool:
    own = {plain(n) for n in names_of(r)}
    f = fields(card)
    said = {plain(card.get("title")), plain(card.get("key"))} | {re.sub(r"(?<=\D)\d{1,2}$", "", plain(v)) for k, v in f.items() if re.search(r"名称|简称|全称|中文名", k)}
    return bool(own & (said - {""})) and bool(ORG.search(f"{card.get('desc') or ''}{card.get('title') or ''}{''.join(f)}"))


def look(cc: str, r: dict) -> dict:
    out = {"cc": cc, "name": r["name"], "card": None}
    for n in names_of(r)[:6]:
        data, _ = fetch(API + urllib.parse.quote(n))
        time.sleep(0.15)
        if not data:
            out["failed"] = True
            continue
        try:
            card = json.loads(data)
        except ValueError:
            continue
        if card.get("id") and about(card, r):
            return {"cc": cc, "name": r["name"], "asked": n, "card": {"id": card["id"], "title": card.get("title"), "desc": card.get("desc"),
                    "abstract": card.get("abstract"), "image": card.get("image") or "", "url": card.get("url") or "", "fields": fields(card)}}
    return out


def read(path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def page_of(r: dict) -> str:
    """What the picture is filed under: the homepage, or the article of an employer that has none."""
    return r.get("website") or "https://baike.baidu.com/item/" + urllib.parse.quote(r["name"])


def run(todo: list, work, path, at_once: int = 4) -> None:
    lock, n = threading.Lock(), 0
    with path.open("a", encoding="utf-8", newline="\n") as f, cf.ThreadPoolExecutor(at_once) as ex:
        for job in cf.as_completed([ex.submit(work, x) for x in todo]):
            x = job.result()
            with lock:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
                n += 1
                f.flush()
                if n % 200 == 0:
                    print(n, "of", len(todo), flush=True)


LOOK = """async (xs) => Promise.all(xs.map(async ([type, b64]) => { try {
  const img = new Image(); img.src = `data:${type};base64,${b64}`; await img.decode();
  const k = Math.min(1, 96 / Math.max(img.width, img.height)), W = Math.max(4, Math.round(img.width * k)), H = Math.max(4, Math.round(img.height * k));
  const cv = document.createElement("canvas"); cv.width = W; cv.height = H;
  const g = cv.getContext("2d", { willReadFrequently: true }); g.fillStyle = "#fff"; g.fillRect(0, 0, W, H); g.imageSmoothingQuality = "high"; g.drawImage(img, 0, 0, W, H);
  const p = g.getImageData(0, 0, W, H).data, at = (x, y) => p.slice(4 * (y * W + x), 4 * (y * W + x) + 3), edge = [];
  for (let x = 0; x < W; x++) edge.push(at(x, 1), at(x, H - 2));
  for (let y = 0; y < H; y++) edge.push(at(1, y), at(W - 2, y));
  let one = 0;
  for (let i = 0; i < edge.length; i += 7) one = Math.max(one, edge.filter((q) => Math.abs(q[0] - edge[i][0]) + Math.abs(q[1] - edge[i][1]) + Math.abs(q[2] - edge[i][2]) < 36).length / edge.length);
  const tones = new Set(); let violet = 0;
  for (let i = 0; i < p.length; i += 4) {
    tones.add((p[i] >> 4) * 256 + (p[i + 1] >> 4) * 16 + (p[i + 2] >> 4));
    if (p[i + 2] >= 225 && p[i + 2] - p[i] > 8 && p[i] > 170 && Math.abs(p[i] - p[i + 1]) < 14) violet++;
  }
  return violet / (W * H) > 0.5 ? "stand-in" : (one < 0.6 && tones.size > 110) || (one < 0.66 && tones.size > 215) ? "photo" : "";
} catch (e) { return "does not open"; } }))"""


def sieve(path) -> None:
    from logos_pick import browser_path
    from playwright.sync_api import sync_playwright
    rows, why = read(path), {}
    has = [r for r in rows if r["pictures"]]
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=browser_path())
        try:
            page = b.new_context(offline=True).new_page()
            for i in range(0, len(has), 100):
                part = has[i:i + 100]
                got = page.evaluate(LOOK, [[r["pictures"][0]["type"], base64.b64encode((WORK / "raw" / r["pictures"][0]["sha"]).read_bytes()).decode()] for r in part])
                for r, w in zip(part, got):
                    if w:
                        r["pictures"], r["not"] = [], w
                        why[w] = why.get(w, 0) + 1
        finally:
            b.close()
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(has) - sum(why.values())} of {len(has)} pictures kept; not a logo: {why}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    HOME.mkdir(parents=True, exist_ok=True)
    recs = {(cc, r["name"]): r for cc in ("cn", "hk") for r in json.loads((ROOT / "dist" / f"{cc}.json").read_text(encoding="utf-8"))}
    data = {cc: json.loads((ROOT / "docs" / "data" / f"{cc}.json").read_text(encoding="utf-8")) for cc in ("cn", "hk")}
    bare = {(cc, x[d["fields"].index("name")]) for cc, d in data.items() for x in d["rows"] if not x[d["fields"].index("logo")]}
    if sys.argv[1:] == ["cards"]:
        done = {(c["cc"], c["name"]) for c in read(CARDS) if not c.get("failed")}
        todo = sorted((k for k in recs if k not in done), key=lambda k: k not in bare)
        print(len(todo), "to look up", flush=True)
        run(todo, lambda k: look(k[0], recs[k]), CARDS)
        return 0
    out = WORK / "fetch-baike.jsonl"
    if sys.argv[1:] == ["founded"]:   # data/baike.json: the year the registered company was founded, with its article
        got, no = {}, ROOT / "data" / "baike-not.txt"   # articles found, on reading, to be about someone else
        others = set(no.read_text(encoding="utf-8").splitlines()) if no.exists() else set()
        for c in read(CARDS):
            if c["cc"] == "cn" and c["name"] in others:
                continue
            r, k = recs.get((c["cc"], c["name"])), c.get("card")
            m = k and re.match(r"(1[6-9]\d\d|20[0-2]\d)", next((v for n, v in k["fields"].items() if re.search(r"成立(时间|日期)|创立时间|创办时间|建立时间", n)), ""))
            if r and m and plain(k["title"]) in {plain(n) for n in names_of(r)}:
                got[f"{c['cc']}:{c['name']}"] = int(m.group(1))
        (ROOT / "data" / "baike.json").write_text("{\n" + ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {v}" for k, v in sorted(got.items())) + "\n}\n", encoding="utf-8")
        print(len(got), "founding years")
        return 0
    if sys.argv[1:] == ["sieve"]:
        sieve(out)
        return 0
    done = {x["website"] for x in read(out)}
    cards = {(c["cc"], c["name"]): c["card"] for c in read(CARDS) if c.get("card")}
    todo = [(page_of(recs[k]), c) for k, c in cards.items() if k in recs and k in bare and c["image"] and page_of(recs[k]) not in done]

    def picture(x: tuple[str, dict]) -> dict:
        data, ctype = fetch(x[1]["image"].split("?")[0] + "?x-bce-process=image/resize,m_lfit,w_240,h_240,limit_1")
        ctype, pics = sniff(data, ctype.split(";")[0].strip().lower()), []
        size = raster_size(data, ctype)
        if data and ctype.startswith("image/") and not (size and min(size) < 32):
            sha = hashlib.sha1(data).hexdigest()
            (WORK / "raw" / sha).write_bytes(data)
            pics = [{"url": x[1]["image"], "sha": sha, "type": ctype}]
        return {"website": x[0], "page": "baike", "pictures": pics}
    print(len(todo), "pictures", flush=True)
    run(todo, picture, out, 12)   # small files from a CDN
    return 0


if __name__ == "__main__":
    sys.exit(main())

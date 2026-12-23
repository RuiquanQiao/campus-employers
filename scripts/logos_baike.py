"""What Baidu Baike's public card says of an employer in China: its picture (as a rule the logo), and fields such as the
year founded. No AI.

    python scripts/logos_baike.py cards       # every employer of cn and hk: .cache/baike/cards.jsonl
    python scripts/logos_baike.py pictures    # the picture of those with no logo: .cache/logos/fetch-baike.jsonl

A card is taken only when it is about the employer: its title, or the company name in it, is one of the employer's own
names, and it describes an organisation. Four requests at a time. It carries on where it stopped.
"""
from __future__ import annotations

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

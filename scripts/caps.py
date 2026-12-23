"""What the listed employers are worth, from the exchanges' delayed quotes. No AI, no key.

    python scripts/caps.py          # every employer with a listing: data/caps.json
    python scripts/caps.py --odd    # and print the listings whose quoted name is another company's (renamed, or a wrong code)

Tencent's quote page (qt.gtimg.cn: Shanghai, Shenzhen, Beijing, Hong Kong, New York, London, Tokyo) and the ASX's own
(Sydney). An employer gets the value only when the quoted company bears its name. A value is a day's: scripts/build_site.py
writes its date beside it. An exchange that doesn't answer leaves the values read before.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "caps.json"
TENCENT = "https://qt.gtimg.cn/q="
ASX = "https://asx.api.markitdigital.com/asx-research/1.0/companies/{}/header"


def codes(listed: str) -> list[str]:
    """上交所 600519 -> sh600519;  NYSE JPM -> usJPM;  LSE BP -> ukBP.;  TSE 7203 -> jp7203;  ASX BHP -> auBHP"""
    out = []
    for part in re.split(r"[；;,，/、]", listed or ""):
        if re.search(r"[(（]", part):   # its parent's listing
            continue
        if (m := re.search(r"(?<!\d)(\d{6})(?!\d)", part)) and re.search(r"上交所|深交所|北交所|SSE|SZSE|BSE", part, re.I):
            c = m.group(1)
            out.append(("bj" if c.startswith("92") or c[0] in "48" else "sh" if c[0] in "69" else "sz") + c)
        elif m := re.search(r"(?:港交所|SEHK|HKEX)\D*(\d{1,5})(?!\d)", part, re.I):
            out.append("hk" + m.group(1).zfill(5))
        elif m := re.search(r"(?:纳斯达克|纽交所|美交所|美股|NYSE(?: American| Arca)?|Nasdaq)[\s:：]*([A-Z][A-Z.\-]{0,5})\b", part, re.I):
            out.append("us" + m.group(1).upper().replace("-", "."))
        elif m := re.search(r"(?:伦交所|LSE)[\s:：]+([A-Z0-9][A-Z0-9.]{0,5})", part):
            c = m.group(1).rstrip(".")
            out.append("uk" + c + ("." if len(c) < 3 else ""))   # London writes a two-letter code with a dot (BP.)
        elif m := re.search(r"(?:东京(?:证交所)?|TSE)\D{0,3}(\d[0-9A-Z]{3})\b", part):
            out.append("jp" + m.group(1))
        elif m := re.search(r"ASX[\s:：]+([A-Z0-9]{3})\b", part):
            out.append("au" + m.group(1))
    return list(dict.fromkeys(out))


def get(url: str) -> bytes:
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                return r.read()
        except OSError:
            continue
    return b""


def num(s: object) -> float:
    try:
        return float(s)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def tencent(part: list[str]) -> dict[str, dict]:
    out = {}
    for code, body in re.findall(r'v_([a-z]{2}[0-9A-Z.]+)="([^"]*)"', get(TENCENT + ",".join(part)).decode("gbk", "replace")):
        f = body.split("~")
        if len(f) < 47:
            continue
        cap, m, day = num(f[45]) * 1e8, code[:2], re.sub(r"\D", "", f[30])[:8]   # in 亿
        cur = {"sh": "CNY", "sz": "CNY", "bj": "CNY", "hk": "HKD", "us": "USD", "jp": "JPY"}.get(m, f[35].strip())
        if cur in ("GBX", "GBp"):
            cap, cur = cap / 100, "GBP"   # London quotes in pence
        if cap > 0 and re.fullmatch(r"[A-Z]{3}", cur) and len(day) == 8:
            out[code] = {"cap": round(cap), "cap_currency": cur, "cap_date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "names": [f[1], f[46]]}
    return out


def asx(code: str) -> dict[str, dict]:
    try:
        d = json.loads(get(ASX.format(code[2:])) or b"{}").get("data") or {}
    except ValueError:
        return {}
    return {code: {"cap": round(num(d["marketCap"])), "cap_currency": "AUD", "cap_date": time.strftime("%Y-%m-%d"), "names": [d.get("displayName") or ""]}} if num(d.get("marketCap")) > 0 else {}


def plain(s: object) -> str:
    s = re.sub(r"[(（].*?[)）]", "", str(s or "")).casefold()
    s = re.sub(r"^\*?s?\*?st(?=[\u4e00-\u9fff])", "", s)   # an exchange's warning mark: *ST超华
    s = re.sub(r"\b(the|incorporated|inc|corporation|corp|company|co|limited|ltd|plc|holdings?|group|llc|sa|nv|ag|se|class [a-c]|com)\b\.?", " ", s)
    return re.sub(r"[\W_]+", "", re.sub(r"(股份)?有限(责任)?公司|控股|集团|股份|-sw$|-w$|-s$", "", s))


def same(names: list, quoted: list) -> bool:
    a, b = {plain(x) for x in names} - {""}, {plain(x) for x in quoted} - {""}
    return any(x == y or (min(len(x), len(y)) >= (2 if re.search(r"[\u4e00-\u9fff]", x + y) else 4) and (x.startswith(y) or y.startswith(x))) for x in a for y in b)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    recs = [(f.stem, r, codes(r.get("listed") or "")) for f in sorted((ROOT / "dist").glob("??.json")) for r in json.loads(f.read_text(encoding="utf-8"))]
    recs = [x for x in recs if x[2]]
    every = sorted({c for _, _, cs in recs for c in cs})
    ten, au = [c for c in every if c[:2] != "au"], [c for c in every if c[:2] == "au"]
    got: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(4) as ex:
        for x in [*ex.map(tencent, [ten[i:i + 60] for i in range(0, len(ten), 60)]), *ex.map(asx, au)]:
            got.update(x)
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    fin = json.loads((ROOT / "data" / "finance.json").read_text(encoding="utf-8"))   # matched there by its registered name
    out, odd = {}, []
    for cc, r, cs in recs:
        key = f"{cc}:{r['name']}"
        q = next((got[c] for c in cs if c in got), None)
        if q and (same([r["name"], r.get("full_name"), *(r.get("aliases") or [])], q["names"]) or (fin.get(key) or {}).get("cap")):
            out[key] = {k: v for k, v in q.items() if k != "names"}
        elif q:
            odd.append((cc, r["name"], r["listed"], q["names"]))
        elif key in old:
            out[key] = old[key]
    OUT.write_text("{\n" + ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v)}" for k, v in sorted(out.items())) + "\n}\n", encoding="utf-8")
    print(f"{len(recs)} employers with a listing, {len(got)} of {len(every)} codes quoted, {len(out)} have a market value, {len(odd)} quoted under another name")
    if "--odd" in sys.argv:
        for x in odd:
            print(*x, sep=" | ")
    return 0


if __name__ == "__main__":
    sys.exit(main())

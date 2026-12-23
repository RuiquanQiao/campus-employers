"""What the listed employers are worth, from the exchanges' delayed quotes. No AI, no key.

    python scripts/caps.py          # every employer with a listing: data/caps.json
    python scripts/caps.py --odd    # and print the listings whose quoted name is another company's (renamed, or a wrong code)

Tencent's quote page (qt.gtimg.cn: Shanghai, Shenzhen, Beijing, Hong Kong, New York, London, Tokyo), Naver's (Seoul) and
the exchanges' own (Sydney, Toronto, Wellington; Euronext in Paris, Amsterdam and Milan: admitted shares x closing price). An employer gets the value only when the quoted company bears its name. A value is a day's: scripts/build_site.py
writes its date beside it. An exchange that doesn't answer leaves the values read before.
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import io
import json
import re
import sys
import time
import unicodedata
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
        elif m := re.search(r"(?:KRX|KOSPI|KOSDAQ|KONEX)\D{0,3}(\d[0-9A-Z]{5})\b", part):
            out.append("kr" + m.group(1))
        elif m := re.search(r"TSX(?:[ -]?V)?[\s:：]+([A-Z][A-Z0-9.\-]{0,8})\b", part):
            out.append("ca" + m.group(1).replace("-", "."))
        elif m := re.search(r"NZX[\s:：]+([A-Z0-9]{3})\b", part):
            out.append("nz" + m.group(1))
        elif m := re.search(r"(?:Euronext(?: Growth)? Milan|Borsa Italiana|Borsa)[\s:：]+([A-Z0-9]{2,6})\b", part):
            out.append("it" + m.group(1))
        elif m := re.search(r"(?:Euronext(?: Growth| Access)?(?: Paris| Amsterdam)?)[\s:：]+([A-Z0-9]{2,6})\b", part):
            out.append("eu" + m.group(1))
    return list(dict.fromkeys(out))


def get(url: str, data: bytes | None = None, kind: str = "application/x-www-form-urlencoded") -> bytes:
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, {"User-Agent": "Mozilla/5.0", **({"Content-Type": kind} if data else {})}), timeout=30) as r:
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


def seoul(part: list[str]) -> dict[str, dict]:
    try:
        rows = json.loads(get("https://polling.finance.naver.com/api/realtime/domestic/stock/" + ",".join(c[2:] for c in part)) or b"{}").get("datas") or []
    except ValueError:
        return {}
    return {"kr" + d["itemCode"]: {"cap": round(num(d.get("marketValueFullRaw"))), "cap_currency": "KRW", "cap_date": d["localTradedAt"][:10], "names": [d.get("stockName") or ""]} for d in rows if num(d.get("marketValueFullRaw")) > 0}


def toronto(code: str) -> dict[str, dict]:
    q = {"query": "query getQuoteBySymbol($symbol: String) { getQuoteBySymbol(symbol: $symbol) { name MarketCap datetime } }", "variables": {"symbol": code[2:]}}
    try:
        d = (json.loads(get("https://app-money.tmx.com/graphql", json.dumps(q).encode(), "application/json") or b"{}").get("data") or {}).get("getQuoteBySymbol") or {}
    except ValueError:
        return {}
    return {code: {"cap": round(num(d["MarketCap"])), "cap_currency": "CAD", "cap_date": (d.get("datetime") or time.strftime("%Y-%m-%d"))[:10], "names": [d.get("name") or ""]}} if num(d.get("MarketCap")) > 0 else {}


def wellington(codes_: list[str]) -> dict[str, dict]:
    page, out = get("https://www.nzx.com/markets/NZSX").decode("utf-8", "replace"), {}
    for c, body in re.findall(r'"code":"([A-Z0-9]{3})","type":"E"(.{0,900}?"capitalisation":\d+)', page):
        cap, name, day = int(body.rsplit(":", 1)[1]), re.search(r'"issuerName":("(?:[^"\\]|\\.)*")', body), re.search(r'"lastUpdatedAt":"([\d-]{10})', body)
        if "nz" + c in codes_ and cap and name and day:
            out["nz" + c] = {"cap": cap, "cap_currency": "NZD", "cap_date": day.group(1), "names": [json.loads(name.group(1))]}
    return out


def euronext(codes_: list[str]) -> dict[str, dict]:
    """The day's list gives symbol, ISIN and closing price; a security's own page the number of shares admitted."""
    mics = {"Euronext Paris": "XPAR", "Euronext Amsterdam": "XAMS", "Euronext Milan": "MTAA", "Euronext Growth Paris": "ALXP", "Euronext Growth Milan": "EXGM"}
    form = b"args[fe_type]=csv&args[fe_layout]=ver&args[fe_decimal_separator]=.&args[fe_date_format]=d/m/Y"
    text, rows = get("https://live.euronext.com/en/pd_es/data/stocks/download?mics=dm_all_stock", form).decode("utf-8-sig", "replace"), {}
    for f in csv.reader(io.StringIO(text), delimiter=";"):
        market = next((m for m in mics if len(f) > 14 and m in f[3].split(", ")), "") or (len(f) > 14 and next((m for m in mics if f[3].startswith(m)), ""))
        code = ("it" if "Milan" in market else "eu") + f[2] if market else ""   # LR is Legrand in Paris, Landi Renzo in Milan
        if code in codes_ and f[4] == "EUR" and num(f[13]) > 0:
            rows.setdefault(code, (f[0], f[1], mics[market], num(f[13]), f[14]))

    def one(code: str) -> dict[str, dict]:
        name, isin, mic, price, day = rows[code]
        t = re.sub(r"<[^>]*>|\s+", " ", get(f"https://live.euronext.com/en/ajax/getFactsheetInfoBlock/STOCK/{isin}-{mic}/fs_tradinginfo_block").decode("utf-8", "replace"))
        m, d = re.search(r"Admitted shares\s+([\d,]+)", t), day.split("/")
        shares = int(m.group(1).replace(",", "")) if m else 0
        return {code: {"cap": round(shares * price), "cap_currency": "EUR", "cap_date": "-".join(d[::-1]), "names": [name]}} if shares and len(d) == 3 else {}

    out: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(4) as ex:
        for x in ex.map(one, rows):
            out.update(x)
    return out


def plain(s: object) -> str:
    s = unicodedata.normalize("NFKD", re.sub(r"[(（].*?[)）]", "", str(s or "")))
    s = unicodedata.normalize("NFC", re.sub(r"[\u0300-\u036f]", "", s)).casefold()   # L'Oréal, quoted as L'OREAL
    s = re.sub(r"\b(class [a-c] )?(subordinate|non-|multiple )?\s*voting shares$", "", s)
    s = re.sub(r"\bbco\b", "banco", re.sub(r"\bbca\b", "banca", re.sub(r"\bet\b|\band\b", "&", s)))
    s = re.sub(r"^\*?s?\*?st(?=[\u4e00-\u9fff])", "", s)   # an exchange's warning mark: *ST超华
    s = re.sub(r"\b(the|incorporated|inc|corporation|corp|company|co|limited|ltd|plc|holdings?|group|llc|sa|nv|ag|se|spa|bv|class [a-c]|com)\b\.?", " ", s)
    return re.sub(r"[\W_]+", "", re.sub(r"(股份)?有限(责任)?公司|주식회사|㈜|控股|集团|股份|-sw$|-w$|-s$", "", s))


def same(names: list, quoted: list) -> bool:
    a, b = {plain(x) for x in names} - {""}, {plain(x) for x in quoted} - {""}
    return any(x == y or (min(len(x), len(y)) >= (2 if re.search(r"[\u4e00-\u9fff\uac00-\ud7a3]", x + y) else 4) and (x.startswith(y) or y.startswith(x))) for x in a for y in b)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    recs = [(f.stem, r, codes(r.get("listed") or "")) for f in sorted((ROOT / "dist").glob("??.json")) for r in json.loads(f.read_text(encoding="utf-8"))]
    recs = [x for x in recs if x[2]]
    every = sorted({c for _, _, cs in recs for c in cs})
    of = {m: [c for c in every if c[:2] == m] for m in ("au", "kr", "ca", "nz", "eu", "it")}
    ten = [c for c in every if c[:2] not in of]
    got: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(4) as ex:
        for x in [*ex.map(tencent, [ten[i:i + 60] for i in range(0, len(ten), 60)]), *ex.map(asx, of["au"]), *ex.map(toronto, of["ca"]), *ex.map(seoul, [of["kr"][i:i + 50] for i in range(0, len(of["kr"]), 50)])]:
            got.update(x)
    got.update(wellington(of["nz"]))
    got.update(euronext([*of["eu"], *of["it"]]))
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

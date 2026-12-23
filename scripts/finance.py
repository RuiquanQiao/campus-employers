"""Figures of the listed employers, from the public listed-company data of Eastmoney (东方财富): no AI, nothing guessed.

    python scripts/finance.py            # fetch (about a minute), match, write data/finance.json
    python scripts/finance.py --cached   # match again from .cache/finance/ without fetching

China's A shares, Hong Kong and US listings: the last full year's revenue, net profit and (A shares, Hong Kong) total
assets, staff, the year founded and (not the US) the market value. An employer is matched by the exchange and code in `listed`,
and its name must be the listed company's: a code shared by a parent and its subsidiary is the parent's only. A Chinese
employer with no `listed` is matched by its registered name, letter for letter.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "finance"
OUT = ROOT / "data" / "finance.json"
API = "https://datacenter.eastmoney.com/securities/api/data/v1/get?"
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://emweb.securities.eastmoney.com/"}
REPORTS = {   # name: (report, filter, columns)
    "a_org": ("RPT_F10_BASIC_ORGINFO", "", "SECUCODE,ORG_NAME,SECURITY_NAME_ABBR,ORG_NAME_EN,EMP_NUM,FOUND_DATE,MAIN_BUSINESS,ACTUAL_HOLDER,BOARD_NAME_LEVEL,LISTING_DATE"),
    "a_fin": ("RPT_F10_FINANCE_MAINFINADATA", "(REPORT_DATE='{y}-12-31')", "SECUCODE,REPORT_DATE,TOTALOPERATEREVE,PARENTNETPROFIT,TOTAL_ASSETS_PK,TOTALOPERATEREVETZ,CURRENCY"),
    "hk_org": ("RPT_HKF10_INFO_ORGPROFILE", "", "SECUCODE,ORG_NAME,SECURITY_NAME_ABBR,ORG_EN_ABBR,EMP_NUM,FOUND_DATE,MAIN_BUSINESS,BELONG_INDUSTRY,LISTING_DATE"),
    "hk_fin": ("RPT_HKF10_FN_MAININDICATOR", '(DATE_TYPE_CODE="001")(REPORT_DATE>=\'{y}-10-01\')', "SECUCODE,REPORT_DATE,OPERATE_INCOME,HOLDER_PROFIT,TOTAL_ASSETS,OPERATE_INCOME_YOY,CURRENCY"),
    # MAININDICATOR calls every figure HKD, also those reported in yuan (Tencent's): the currency is this report's
    "hk_cur": ("RPT_HKF10_FN_GMAININDICATOR", '(DATE_TYPE_CODE="001")(REPORT_DATE>=\'{y}-10-01\')', "SECUCODE,REPORT_DATE,OPERATE_INCOME,CURRENCY_ABBR"),
    "us_org": ("RPT_USF10_INFO_ORGPROFILE", "", "SECUCODE,ORG_NAME,SECURITY_NAME_ABBR,ORG_EN_ABBR,EMP_NUM,FOUND_DATE,BELONG_INDUSTRY"),
    "us_fin": ("RPT_USF10_FN_GMAININDICATOR", '(DATE_TYPE_CODE="001")(REPORT_DATE>=\'{y}-10-01\')', "SECUCODE,REPORT_DATE,OPERATE_INCOME,PARENT_HOLDER_NETPROFIT,OPERATE_INCOME_YOY,CURRENCY_ABBR"),
    "a_cap": ("RPT_VALUEANALYSIS_DET", "(TRADE_DATE='{d}')", "SECUCODE,TOTAL_MARKET_CAP"),   # {d}: the last trading day
    "hk_cap": ("RPT_CUSTOM_HKF10_FN_MAININDICATORMAX", "", "SECUCODE,TOTAL_MARKET_CAP"),
}


def get(url: str) -> dict:
    for wait in (0, 1, 3, 6):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            err = e
    raise RuntimeError(f"{url[:120]}: {err}")


def report(name: str, year: int, day: str = "") -> list[dict]:
    rep, flt, cols = REPORTS[name]

    def page(n: int) -> dict:
        q = {"reportName": rep, "columns": cols, "pageSize": 500, "pageNumber": n, "source": "HSF10", "client": "PC",
             "sortColumns": "SECUCODE", "sortTypes": 1}
        if flt:
            q["filter"] = flt.format(y=year, d=day)
        return get(API + urllib.parse.urlencode(q)).get("result") or {"pages": 0, "data": []}
    first = page(1)
    rows = list(first["data"])
    with cf.ThreadPoolExecutor(3) as ex:
        for r in ex.map(page, range(2, first["pages"] + 1)):
            rows += r["data"]
    return rows


def plain(s: str) -> str:
    s = re.sub(r"[\(（].*?[\)）]", "", str(s or "")).casefold()
    s = re.sub(r"\b(the|incorporated|inc|corporation|corp|company|co|limited|ltd|plc|holdings?|group|llc|sa|nv|ag|se|class [a-c]|com)\b\.?", " ", s)
    s = re.sub(r"(股份)?有限(责任)?公司|控股|集团|股份|科技$|-sw$|-w$|-s$", "", s)
    return re.sub(r"[\s\W_]+", "", s)


def same(rec: dict, org: dict) -> bool:
    """The employer is the listed company itself: one's name is, or begins, the other's."""
    a = {plain(x) for x in [rec["name"], rec.get("full_name"), *(rec.get("aliases") or [])]} - {""}
    b = {plain(org.get(k)) for k in ("ORG_NAME", "SECURITY_NAME_ABBR", "ORG_NAME_EN", "ORG_EN_ABBR")} - {""}
    return any(x == y or (min(len(x), len(y)) >= 2 and (x.startswith(y) or y.startswith(x) or (len(x) >= 3 and x in y) or (len(y) >= 3 and y in x))) for x in a for y in b)


def closeness(rec: dict, org: dict) -> int:
    """Of employers sharing a code, which is the listed company: the whole name first, else the shortest."""
    a = {plain(x) for x in [rec["name"], rec.get("full_name")]} - {""}
    b = {plain(org.get(k)) for k in ("ORG_NAME", "SECURITY_NAME_ABBR", "ORG_NAME_EN", "ORG_EN_ABBR")} - {""}
    return (0 if a & b else 100) + len(rec["name"])


def codes(listed: str) -> list[str]:
    """上交所科创板 688167 -> 688167.SH;  SEHK 0005 -> 00005.HK;  NYSE JPM -> JPM.US"""
    out = []
    for part in re.split(r"[；;,，/]", listed or ""):
        if re.search(r"[\(（]", part):   # "SEHK 0002 (CLP Holdings)": the parent's listing
            continue
        m = re.search(r"(?<!\d)(\d{6})(?!\d)", part)
        if m and re.search(r"上交所|深交所|北交所|SSE|SZSE|BSE", part, re.I):
            c = m.group(1)
            out.append(c + (".SH" if c[0] in "69" and not c.startswith("92") else ".BJ" if c[0] in "48" or c.startswith("92") else ".SZ"))
            continue
        m = re.search(r"(?:港交所|SEHK|HKEX)\D*(\d{1,5})", part, re.I)
        if m:
            out.append(m.group(1).zfill(5) + ".HK")
            continue
        m = re.search(r"(?:纳斯达克|纽交所|美交所|NYSE(?: American)?|Nasdaq)[\s:：]+([A-Z][A-Z.\-]{0,5})\b", part, re.I)
        if m:
            out.append(m.group(1).upper().replace("-", ".") + ".US")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cached", action="store_true")
    ap.add_argument("--year", type=int, default=time.localtime().tm_year - 1)
    ap.add_argument("--all", action="store_true", help="fetch the yearly reports again too, not only market values")
    ap.add_argument("--odd", action="store_true", help="print the listings whose name is another company's")
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    if not a.cached:
        with cf.ThreadPoolExecutor(4) as ex:
            jobs = {k: ex.submit(report, k, a.year) for k in REPORTS
                    if k != "a_cap" and (a.all or k == "hk_cap" or not (CACHE / f"{k}.json").exists())}
            for k, j in jobs.items():
                (CACHE / f"{k}.json").write_text(json.dumps(j.result(), ensure_ascii=False), encoding="utf-8")
                print(k, len(j.result()), flush=True)
        for back in range(1, 12):   # the last day the exchanges were open
            d = time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400))
            caps = report("a_cap", a.year, d)
            if caps:
                (CACHE / "a_cap.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
                (CACHE / "day").write_text(d, encoding="utf-8")
                print("a_cap", len(caps), d)
                break
    day = (CACHE / "day").read_text(encoding="utf-8")
    load = lambda k: json.loads((CACHE / f"{k}.json").read_text(encoding="utf-8"))  # noqa: E731
    us = lambda c: re.sub(r"\.[A-Z]+$", "", c).replace("_", ".") + ".US"  # noqa: E731
    org, fin, cap, by_name = {}, {}, {}, {}
    for b in ("a", "hk", "us"):
        fix = us if b == "us" else (lambda c: c)
        for r in load(f"{b}_org"):
            org[fix(r["SECUCODE"])] = r
            if b == "a" and re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", r["SECUCODE"]):
                by_name[str(r["ORG_NAME"])] = r["SECUCODE"]
        for r in load(f"{b}_fin"):
            c = fix(r["SECUCODE"])
            if c not in fin or str(r["REPORT_DATE"]) > str(fin[c]["REPORT_DATE"]):
                fin[c] = r
        if b == "hk":
            cur_of = {(r["SECUCODE"], str(r["REPORT_DATE"])[:7]): r for r in load("hk_cur")}
            for c, r in fin.items():
                if c.endswith(".HK"):
                    g = cur_of.get((c, str(r["REPORT_DATE"])[:7])) or {}
                    same_sum = g.get("OPERATE_INCOME") and abs(g["OPERATE_INCOME"] - (r.get("OPERATE_INCOME") or 0)) < 0.03 * abs(g["OPERATE_INCOME"])
                    r["CURRENCY"] = g.get("CURRENCY_ABBR") if same_sum else ""   # in doubt: no sums at all
        for r in load(f"{b}_cap") if b != "us" else []:
            if isinstance(r.get("TOTAL_MARKET_CAP"), (int, float)) and r["TOTAL_MARKET_CAP"] > 0:
                cap[r["SECUCODE"]] = r["TOTAL_MARKET_CAP"]
    out: dict[str, dict] = {}
    odd, n_listed = [], 0
    best: dict[tuple, tuple] = {}   # (country, code) -> (closeness, key): one employer per listing
    for cc in ("cn", "hk", "us", "gb", "sg", "au", "de", "jp", "ca", "nz", "fr", "nl", "it", "kr"):
        for rec in json.loads((ROOT / "dist" / f"{cc}.json").read_text(encoding="utf-8")):
            cs = codes(rec.get("listed") or "")
            if not cs and cc == "cn" and rec.get("full_name") in by_name and not rec.get("listed"):
                cs = [by_name[rec["full_name"]]]
            cs = [c for c in cs if c in org or c in fin]
            n_listed += bool(cs)
            mine = [c for c in cs if c in org and same(rec, org[c])]
            if cs and not mine:
                odd.append((cc, rec["name"], rec.get("listed"), [org.get(c, {}).get("ORG_NAME") for c in cs]))
            if not mine:
                continue
            c = next((x for x in mine if x in fin), mine[0])   # mainland report first, as `listed` gives them
            o, f = org[c], fin.get(c) or {}
            near = closeness(rec, o)
            if (cc, c) in best:
                if best[(cc, c)][0] <= near:
                    continue
                out.pop(best[(cc, c)][1], None)
            best[(cc, c)] = (near, f"{cc}:{rec['name']}")
            v: dict = {"code": c}
            if rec["nature"] == "cn.foreign" or (cc not in ("cn", "hk", "us")):   # a local arm: the figures are its group's
                v["group"] = True
            emp = max((int(org[x].get("EMP_NUM") or 0) for x in mine), default=0)
            if emp > 0:
                v["employees"] = emp
            m = re.match(r"(1[6-9]|20)\d\d", str(o.get("FOUND_DATE") or ""))
            if m:
                v["founded"] = int(m.group(0))
            cur = f.get("CURRENCY") or f.get("CURRENCY_ABBR") or ""
            cur = {"人民币": "CNY", "港元": "HKD", "美元": "USD"}.get(cur, cur)
            if f and re.fullmatch(r"[A-Z]{3}", cur):
                v["period"], v["currency"] = str(f["REPORT_DATE"])[:7], cur
                for k, xs in (("revenue", ("TOTALOPERATEREVE", "OPERATE_INCOME")), ("profit", ("PARENTNETPROFIT", "HOLDER_PROFIT", "PARENT_HOLDER_NETPROFIT")),
                              ("assets", ("TOTAL_ASSETS_PK", "TOTAL_ASSETS"))):
                    x = next((f[y] for y in xs if f.get(y) is not None), None)
                    if x is not None:
                        v[k] = round(float(x))
                g = next((f[y] for y in ("TOTALOPERATEREVETZ", "OPERATE_INCOME_YOY") if f.get(y) is not None), None)
                if g is not None and abs(float(g)) < 1000:
                    v["growth"] = round(float(g), 1)
            for x in mine:
                if x in cap:
                    v["cap"], v["cap_currency"], v["cap_date"] = round(cap[x]), "HKD" if x.endswith(".HK") else "CNY", day
                    break
            v["business"] = str(o.get("MAIN_BUSINESS") or "")[:200]
            v["controller"] = str(o.get("ACTUAL_HOLDER") or "")[:60]
            out[f"{cc}:{rec['name']}"] = v
    OUT.write_text("{\n" + ",\n".join(json.dumps(k, ensure_ascii=False) + ": " + json.dumps(v, ensure_ascii=False) for k, v in sorted(out.items())) + "\n}\n", encoding="utf-8")
    print(f"{n_listed} employers with a listing known here, {len(out)} matched, {len(odd)} under another company's name; "
          + ", ".join(f"{k} {sum(k in v for v in out.values())}" for k in ("employees", "revenue", "profit", "assets", "cap", "founded")))
    if a.odd:
        for x in odd:
            print(*x, sep=" | ")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

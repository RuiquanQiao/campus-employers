"""Figures of employers that are not listed: data/figures.tsv, each value with its period and the page it was read from.

    python scripts/figures.py baike      # .cache/lists/baike.tsv: the dated, exact figures of Baidu Baike's cards
    python scripts/figures.py merge      # data/figures.tsv from .cache/lists/*.tsv, matched by the employer's own names

A list's file: country, name, other_name, field, value, currency, period, source. A name must be exactly one of the
employer's (its registered name, its name or an alias), whatever its case, spaces and legal form; a value two
sources give at more than 3x each other, or two national lists of one year at more than 1.4x, is left out. No AI.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LISTS = ROOT / ".cache" / "lists"
OUT = ROOT / "data" / "figures.tsv"
HEAD = "country\tname\tother_name\tfield\tvalue\tcurrency\tperiod\tsource"
FIELDS = {"年营业额": "revenue", "营业收入": "revenue", "年营收额": "revenue", "年营业收入": "revenue", "营业额": "revenue", "员工数": "employees",
          "员工人数": "employees", "员工数量": "employees", "员工规模": "employees", "员工": "employees", "员工总数": "employees", "净利润": "profit",
          "总资产": "assets", "资产总额": "assets", "资产规模": "assets", "资产": "assets", "公司估值": "valuation", "企业估值": "valuation"}
UNIT = {"": 1, "万": 1e4, "百万": 1e6, "千万": 1e7, "亿": 1e8, "万亿": 1e12}
CUR = {"元": "CNY", "元人民币": "CNY", "人民币": "CNY", "美元": "USD", "港元": "HKD", "港币": "HKD", "欧元": "EUR", "日元": "JPY"}
LATEST = {"revenue": 2025, "profit": 2025}   # a whole year that has ended


def fields(c: object) -> dict[str, str]:
    out: dict[str, str] = {}

    def go(x: object) -> None:
        for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
            out.setdefault(str(k), v) if isinstance(v, str) else go(v)
    go(c or {})
    return out


def read(field: str, text: str) -> tuple[int, str, str] | None:
    """'55.93亿元(2024年)12' -> (5593000000, 'CNY', '2024'); None for a half year, no year, 'more than', 'about'."""
    s = re.sub(r"[\s,，]+", "", text)
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(万亿|百万|千万|亿|万|)(元人民币|人民币|美元|港元|港币|欧元|日元|元|名员工|人|名)\d*[(（](?:截至)?(20\d\d)(?:年?(?:12月(?:31日?)?|年?末|年?底|度|年报)?)年?[)）]\d*", s)
    if not m:
        return None
    n, unit, of, year = float(m[1]) * UNIT[m[2]], m[2], m[3], int(m[4])
    if (field == "employees") != (of not in CUR) or not 2021 <= year <= LATEST.get(field, 2026):
        return None
    if field == "employees" and not 1 <= n <= 2_000_000 or field in ("revenue", "assets", "valuation") and not 1e6 <= n <= 6e13:
        return None
    return round(n), CUR.get(of, ""), str(year)


def baike() -> None:
    bad = {x.split("\t")[0] for x in (ROOT / "data" / "baike-not.txt").read_text(encoding="utf-8").splitlines()}
    out, n = [HEAD], collections.Counter()
    for line in (ROOT / ".cache" / "baike" / "cards.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        c = d.get("card") or {}
        if not c or d["name"] in bad:
            continue
        seen = set()
        for k, v in fields(c).items():
            f = FIELDS.get(k)
            got = read(f, v) if f and f not in seen else None
            if got:
                seen.add(f)
                n[f] += 1
                out.append("\t".join([d["cc"], "=" + d["name"], "", f, str(got[0]), got[1], got[2], (c.get("url") or "https://baike.baidu.com/item/" + d["asked"]).split("?")[0]]))
    LISTS.mkdir(parents=True, exist_ok=True)
    (LISTS / "baike.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(dict(n))


LEGAL = r"(股份)?有限(责任)?公司|股份公司|주식회사|株式会社|合同会社"


def key(s: str) -> str:
    s = re.sub(r"[(（](?:集团|group)[)）]", "集团", (s or "").casefold())
    s = re.sub(r"[(（][^)）]*[)）]", lambda m: m[0] if re.search(r"中国|国际|北京|上海|香港", m[0]) else "", s)
    s = re.sub(LEGAL, "", s)
    s = re.sub(r"\b(the|incorporated|inc|corporation|corp|company|co|limited|ltd|plc|llc|llp|lp|sa|sas|nv|bv|ag|se|spa|srl|gmbh|kg|kgaa|pty|holdings?|group)\b\.?", " ", s)
    return re.sub(r"[\W_]+", "", s)


# The lists in the order they are believed. Fortune's, the enterprise confederation's and the provinces' count banks,
# insurers and brokers by gross income, about 1.8 times the revenue they report (seen on the listed ones), so none of
# theirs is taken for those.
NATIONAL = ("cn-fortune500", "cn-private500", "cn-private-manufacturing500", "cn-private-service100", "cn-zheshang500", "cn-manufacturing500",
            "cn-500", "cn-securities", "cn-trust", "cn-insurance", "cn-service500-2025")
OWN_REPORT = ("cn-private500", "cn-zheshang500", "cn-securities", "cn-trust", "cn-insurance")
PLACE = re.compile(r"[(（](?!集团|控股|股份|group|中国|china)[^)）]*[)）]", re.I)   # 格力电器(合肥): a subsidiary, not its parent


def rank(stem: str) -> int:
    return 0 if stem == "baike" else 40 - NATIONAL.index(stem) if stem in NATIONAL else 10 if stem.startswith("cn-") else 30


def fortune_rate(recs: dict, names: dict, fin: dict) -> float:
    """Yuan to the dollar in Fortune's list, from the listed companies in it whose own reports are in yuan."""
    q = []
    for line in (LISTS / "cn-fortune500.tsv").read_text(encoding="utf-8").splitlines()[1:]:
        c = (line.split("\t") + [""] * 8)[:8]
        own = next((names[("cn", key(x))] for x in c[1:3] if x and names.get(("cn", key(x)))), set())
        f = fin.get(f"cn:{next(iter(own))}") if len(own) == 1 else None
        if c[3] == "revenue" and f and f.get("currency") == "CNY" and f.get("revenue"):
            q.append(f["revenue"] / float(c[4]))
    q = sorted(x for x in q if 6 < x < 8.5)
    print(f"Fortune's dollar: {q[len(q) // 2]:.4f} yuan, middle half {q[len(q) // 4]:.4f} to {q[3 * len(q) // 4]:.4f}, of {len(q)}")
    return q[len(q) // 2]


def merge() -> None:
    names: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    recs = {}
    for p in sorted((ROOT / "dist").glob("??.json")):
        for r in json.loads(p.read_text(encoding="utf-8")):
            recs[(p.stem, r["name"])] = r
            for x in [r["name"], r.get("full_name"), *(r.get("aliases") or [])]:
                if len(k := key(x or "")) >= 2:
                    names[(p.stem, k)].add(r["name"])
    got: dict[tuple, list] = collections.defaultdict(list)
    count = collections.Counter()
    fin = json.loads((ROOT / "data" / "finance.json").read_text(encoding="utf-8"))
    yuan = fortune_rate(recs, names, fin)
    for p in sorted(LISTS.glob("*.tsv")):
        for line in p.read_text(encoding="utf-8").splitlines()[1:]:
            c = (line.split("\t") + [""] * 8)[:8]
            cc, name, other, field, value, cur, period, src = (x.strip() for x in c)
            if not re.match(r"https?://", src) or field == "employees" and not value.isdigit():
                count["bad line"] += 1
                continue
            if p.stem.startswith("cn-") and (PLACE.search(name) or PLACE.search(other)):
                count["a subsidiary's"] += 1
                continue
            own = {name[1:]} if name.startswith("=") else next((names[(cc, key(x))] for x in (name, other) if x and names.get((cc, key(x)))), set())
            own = {x for x in own if (cc, x) in recs}
            if p.stem == "baike" and period < "2023":
                count["old"] += 1
                continue
            if len(own) != 1:
                count["several" if own else "not ours"] += 1
                continue
            n = own.pop()
            if p.stem.startswith("cn-") and field == "revenue" and p.stem not in OWN_REPORT and re.search("银行|保险|人寿|财险|信用社|农信|证券|金融", " ".join([n, recs[(cc, n)].get("industry") or "", recs[(cc, n)].get("sub") or ""])):
                count["a bank's gross income"] += 1
                continue
            if p.stem == "cn-fortune500" and cur == "USD" and cc == "cn":
                value, cur = f"{float(value) * yuan:.4g}", "CNY"
                value = str(int(float(value)))
            got[(cc, n, field)].append((period, rank(p.stem), value, cur, src))

    def odd(cc: str, name: str, field: str, value: str, cur: str, src: str) -> bool:
        """A unit gone wrong or another company's figure, in an encyclopedia anyone writes: more than its parent makes,
        or an amount per head no company has."""
        if "baike.baidu.com" not in src or field == "valuation":
            return False
        up = fin.get(f"{cc}:{recs[(cc, name)].get('parent') or ''}") or {}
        if up.get(field) and (field == "employees" or up.get("currency") == cur) and float(value) > up[field]:
            return True
        if field == "revenue" and float(value) > 4e12:
            return True
        heads = next((float(v[2]) for v in got.get((cc, name, "employees"), [])), 0)
        return field == "revenue" and cur == "CNY" and heads > 0 and not 3e4 < float(value) / heads < 1e8
    out = [HEAD.replace("\tother_name", "")]
    for (cc, name, field), vs in sorted(got.items()):
        vs.sort(key=lambda v: (v[1] > 0, v[0][:4], v[1]), reverse=True)   # a published list before the encyclopedia, then the later year
        same = [(v[0][:4], v[1], float(v[2])) for v in vs if v[3] == vs[0][3] and field != "funding" and float(v[2]) > 0]
        year = [x for y, k, x in same if y == same[0][0] and k >= 20]
        if same and (max(x[2] for x in same) > 3 * min(x[2] for x in same) or year and field != "valuation" and max(year) > 1.4 * min(year)):
            count["at odds"] += 1
            continue
        period, _, value, cur, src = vs[0]
        listed = recs[(cc, name)].get("listed") or ""
        if field in ("valuation", "funding") and listed and "(parent)" not in listed:
            count["listed since"] += 1
            continue
        if odd(cc, name, field, value, cur, src):
            count["odd"] += 1
            continue
        out.append("\t".join([cc, name, field, value, cur, period, src]))
        count[field] += 1
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(dict(count))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"baike": baike, "merge": merge}[sys.argv[1]]()

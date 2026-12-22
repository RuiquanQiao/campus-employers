"""What each employer's homepage says of itself: its title, description and first lines about the company. No AI.

    python scripts/pages.py --shard 0/6

For the agents that write the introductions (PROFILE_BRIEF.md) to check what they know against, never copied: many are
slogans, and a lapsed domain may show another business. Written to .cache/pages/<n>of<total>.jsonl; carries on there.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import html
import json
import re
import sys

from logos import HIJACKED, ROOT, domain, employers, get
from verify_sites import decode, names

OUT = ROOT / ".cache" / "pages"


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", s or ""))).strip()


def one(url: str, recs: list[dict]) -> dict:
    try:
        _, raw, ctype = get(url, "text/html", 400_000, timeout=9)
    except Exception:  # noqa: BLE001
        return {"website": url}
    m = re.search(r"charset=([\w-]+)", ctype)
    text = decode(raw, m.group(1) if m else "")
    low = html.unescape(text).casefold()
    if HIJACKED.search(low) and not any(n.casefold() in low for r in recs for n in names(r)):
        return {"website": url}
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    desc = ""
    for tag in re.findall(r"<meta\b[^>]{0,3000}>", text, re.I):
        if re.search(r"""(name|property)\s*=\s*["']?(og:)?description""", tag, re.I):
            c = re.search(r"""content\s*=\s*(["'])(.*?)\1""", tag, re.I | re.S)
            if c and len(c.group(2)) > len(desc):
                desc = c.group(2)
    body = clean(re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", text, flags=re.I | re.S))
    said = re.search(r"[^。.!?]{0,60}(成立于|创立于|始建于|创建于|founded in|established in|is a leading|設立|gegründet)[^。.!?]{0,140}", body, re.I)
    return {"website": url, "title": clean(title.group(1))[:90] if title else "", "desc": clean(desc)[:260],
            "said": said.group(0).strip()[:220] if said else ""}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    n, total = map(int, a.shard.split("/"))
    OUT.mkdir(parents=True, exist_ok=True)
    log = OUT / f"{n}of{total}.jsonl"
    done = {json.loads(x)["website"] for x in log.read_text(encoding="utf-8").splitlines()} if log.exists() else set()
    work = [(u, rs) for u, rs in employers().items()
            if u not in done and int(hashlib.sha1(domain(u).encode()).hexdigest(), 16) % total == n]
    got = 0
    with log.open("a", encoding="utf-8") as f, cf.ThreadPoolExecutor(32) as pool:
        for fut in cf.as_completed([pool.submit(one, u, rs) for u, rs in work]):
            r = fut.result()
            got += bool(r.get("desc") or r.get("title"))
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
    print(f"shard {a.shard}: {got} of {len(work)} homepages read")
    return 0


if __name__ == "__main__":
    sys.exit(main())

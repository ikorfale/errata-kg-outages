#!/usr/bin/env python3
"""v2 adapter: AO Astana-REK (Astana city, astrec.kz), the rolling page "Внеплановые отключения электроэнергии".

Usage: arek.py PAGE.html -> JSON lines {date, time_from, time_to, unit, object, kind, where}

Shape (seen 14.12.2026): free text, not a table. A notice opens with "... сообщает, что 11.12.2026 г. будет
прекращена подача ...", then "Район X:" lines; under a district each item is equipment/work lines, one or more
time lines ("с 14:00-15:00ч.", "с 15:00ч. до 16:00ч.   11.12.26г." with its own date), then address lines until
the next equipment line, district or notice. One record per time window. The page is overwritten as new notices
come, so the collector keeps every version (rolling=True). Lines that fit nowhere are returned as skipped.
"""
import json, re, sys
from bs4 import BeautifulSoup

NOTICE = re.compile(r"сообщает,\s*что\s*(\d{1,2})\.(\d{2})\.(\d{4})")
DISTRICT = re.compile(r"^Район\s+([^:]+):\s*$")
WIN = re.compile(r"(\d{1,2})[:.](\d{2})\s*ч?\.?\s*(?:-|–|до)\s*(\d{1,2})[:.](\d{2})")
ITEMDATE = re.compile(r"(\d{1,2})\.(\d{2})\.(\d{2,4})\s*г")
EQUIP = re.compile(r"(ВЛ-|КЛ-|КТП|\bТП-|\bРП|\bПС\b|кВ|\bяч\.?|Замена|Включение|Подключение|Монтаж|Ремонт)", re.I)
# 15.12: the site sometimes serves the footer in Kazakh or English even under /ru/; any of the three ends the notices
START, ENDS = "Внеплановые отключения электроэнергии", ("Служба поддержки", "Қолдау қызметі", "Support service")


def lines(html):
    s = BeautifulSoup(html, "html.parser")
    for x in s(["script", "style"]):
        x.decompose()
    t = s.get_text("\n", strip=True)
    t = t[t.rfind(START, 0, t.find("сообщает")) + len(START):]   # the heading just before the first notice
    cut = [t.find(e) for e in ENDS if e in t]
    t = t[:min(cut)] if cut else t
    t = re.sub(r"(?m)^Р\n(айон)", r"Р\1", t)            # drop-cap "Р" split from "айон"
    return [re.sub(r"\s+", " ", l).strip() for l in t.split("\n") if l.strip()]


def parse(html):
    out, skipped = [], []
    date = unit = None
    item = None   # {"object": [], "wins": [], "date": d, "where": []}

    def flush():
        nonlocal item
        if item and item["wins"]:
            for a, b in item["wins"]:
                out.append({"date": item["date"], "time_from": a, "time_to": b, "unit": unit or "",
                            "object": " ".join(item["object"]), "kind": "", "where": "; ".join(item["where"])})
        elif item and (item["object"] or item["where"]):
            skipped.append("no time: " + " / ".join(item["object"] + item["where"])[:120])
        item = None

    for l in lines(html):
        m = NOTICE.search(l)
        if m:
            flush(); date = "%s-%s-%02d" % (m[3], m[2], int(m[1])); unit = None; continue
        m = DISTRICT.match(l)
        if m:
            flush(); unit = "Район " + m[1].strip(); continue
        w = WIN.search(l) if re.match(r"^с\s*\d", l) else None
        if w:
            if item is None or item["where"]:
                flush(); item = {"object": [], "wins": [], "date": date, "where": []}
            item["wins"].append(("%02d:%s" % (int(w[1]), w[2]), "%02d:%s" % (int(w[3]), w[4])))
            d = ITEMDATE.search(l[w.end():])
            if d:
                y = d[3] if len(d[3]) == 4 else "20" + d[3]
                item["date"] = "%s-%s-%02d" % (y, d[2], int(d[1]))
            continue
        if date is None:
            skipped.append(l[:120]); continue
        if item is None or (item["wins"] and EQUIP.search(l)):
            flush(); item = {"object": [l], "wins": [], "date": date, "where": []}
        elif not item["wins"]:
            item["object"].append(l)
        else:
            item["where"].append(l.rstrip(",."))
    flush()
    return out, skipped


if __name__ == "__main__":
    recs, skipped = parse(open(sys.argv[1], encoding="utf-8", errors="ignore").read())
    for r in recs:
        print(json.dumps(r, ensure_ascii=False))
    for k in skipped:
        print("SKIP", k, file=sys.stderr)
    print("records %d, skipped %d, empty 'where' %d" % (len(recs), len(skipped), sum(not r["where"] for r in recs)), file=sys.stderr)

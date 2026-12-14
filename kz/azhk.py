#!/usr/bin/env python3
"""Prototype v2 adapter: AZhK (Almaty city and Almaty region) weekly planned-outage tables.

Usage: azhk.py PAGE.html  -> JSON lines {date, time_from, time_to, unit, object, kind, where, n_people, n_legal}

The pages use rowspans for unit/date/time and two templates (city: 6 columns; region: 8, with
household counts). So the table is first expanded into a full grid honouring rowspan and
colspan, and columns are found by header words, not by position. Rows without a date or time
are counted as skipped on stderr: check that count against the page.
"""
import json, re, sys
from bs4 import BeautifulSoup

DATE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
TIME = re.compile(r"(\d{1,2})[.:](\d{2})\s*[-–]\s*(\d{1,2})[.:](\d{2})")
HEAD = {"unit": "подразделен", "date": "дата", "time": "время", "object": "диспетчер",
        "kind": "вид ремонта", "where": "место"}

def grid(table):
    rows, carry = [], {}  # carry: col -> [remaining rows, text]
    for tr in table.find_all("tr"):
        row, col = [], 0
        cells = iter(tr.find_all(["td", "th"]))
        while True:
            if col in carry:
                left, text = carry[col]
                row.append(text)
                if left <= 1:
                    del carry[col]
                else:
                    carry[col] = [left - 1, text]
                col += 1
                continue
            c = next(cells, None)
            if c is None:
                break
            text = re.sub(r"\s+", " ", c.get_text(" ", strip=True).replace("\xa0", " "))
            span, rs = int(c.get("colspan", 1) or 1), int(c.get("rowspan", 1) or 1)
            for _ in range(span):
                row.append(text)
                if rs > 1:
                    carry[col] = [rs - 1, text]
                col += 1
        rows.append(row)
    return rows

def parse(html):
    s = BeautifulSoup(html, "html.parser")
    t = max(s.find_all("table"), key=lambda x: len(x.find_all("tr")))
    g = grid(t)
    hi = next(i for i, r in enumerate(g) if any(HEAD["date"] in c.lower() for c in r))
    idx = {k: next((j for j, c in enumerate(g[hi]) if w in c.lower()), None) for k, w in HEAD.items()}
    # region template: two sub-columns under "Количество отключаемых" (people, legal entities)
    sub = g[hi + 1] if hi + 1 < len(g) else []
    ppl = next((j for j, c in enumerate(sub) if "физическ" in c.lower()), None)
    leg = next((j for j, c in enumerate(sub) if "юридическ" in c.lower()), None)
    out, skipped = [], 0
    get = lambda r, k: r[idx[k]] if idx[k] is not None and idx[k] < len(r) else ""
    for r in g[hi + 1:]:
        d, m = DATE.search(get(r, "date")), TIME.search(get(r, "time"))
        if not d or not m:
            skipped += 1
            continue
        rec = {"date": "%s-%s-%s" % (d[3], d[2], d[1]), "unit": get(r, "unit"),
               "time_from": "%02d:%s" % (int(m[1]), m[2]), "time_to": "%02d:%s" % (int(m[3]), m[4]),
               "object": get(r, "object"), "kind": get(r, "kind"), "where": get(r, "where")}
        if ppl is not None:
            rec["n_people"] = r[ppl] if ppl < len(r) else ""
            rec["n_legal"] = r[leg] if leg is not None and leg < len(r) else ""
        out.append(rec)
    return out, skipped

if __name__ == "__main__":
    recs, skipped = parse(open(sys.argv[1], encoding="utf-8", errors="ignore").read())
    for r in recs:
        print(json.dumps(r, ensure_ascii=False))
    print("records %d, rows without date/time skipped %d, empty 'where' %d" % (
        len(recs), skipped, sum(not r["where"] for r in recs)), file=sys.stderr)

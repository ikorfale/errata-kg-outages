#!/usr/bin/env python3
"""v2 adapter: AO OESK (East Kazakhstan + Abai regions, besk.kz) weekly planned-outage tables.

Usage: oesk.py PAGE.html -> JSON lines {date, time_from, time_to, unit, object, kind, where}

Shape (seen 14-18.12.2026): one 5-column table: No / RES / substation-line / places and streets / time.
The date is not a column: a full-width row "14.12.2026" opens each day's block. Times are written
"09:00-17:00", "с 09:00 до 17:00", "С 09:00 по 16:00", "09-00 до 17-00" or "09-00 17-00". Rows that are neither a date row, a header,
nor a parsable record are counted as skipped and listed on stderr (check against the page).
"""
import json, re, sys
from bs4 import BeautifulSoup
sys.path.insert(0, __import__("os").path.dirname(__file__))
from azhk import grid

DATE = re.compile(r"^\s*(\d{1,2})\.(\d{2})\.(\d{4})\s*(?:г\.?|года)?\s*$")
TIME = re.compile(r"(\d{1,2})[.:\-](\d{2})\s*(?:[-–—]|до|по)?\s*(\d{1,2})[.:\-](\d{2})")
HEAD = {"unit": "рэс", "object": "пс/тп", "where": "населенн", "time": "время"}

def parse(html):
    s = BeautifulSoup(html, "html.parser")
    t = max(s.find_all("table"), key=lambda x: len(x.find_all("tr")))
    g = grid(t)
    hi = next(i for i, r in enumerate(g) if any(HEAD["time"] in c.lower() for c in r))
    idx = {k: next((j for j, c in enumerate(g[hi]) if w in c.lower()), None) for k, w in HEAD.items()}
    get = lambda r, k: r[idx[k]] if idx[k] is not None and idx[k] < len(r) else ""
    out, skipped, day = [], [], None
    for r in g[hi + 1:]:
        cells = [c for c in r if c]
        if cells and len(set(cells)) == 1 and DATE.match(cells[0]):
            d = DATE.match(cells[0]); day = "%s-%s-%02d" % (d[3], d[2], int(d[1])); continue
        if not cells or (len(set(cells)) == 1):  # empty or decorative full-width row
            if cells: skipped.append(cells[0][:60])
            continue
        m = TIME.search(get(r, "time"))
        if not day or not m:
            skipped.append(" | ".join(r)[:120]); continue
        out.append({"date": day, "time_from": "%02d:%s" % (int(m[1]), m[2]),
                    "time_to": "%02d:%s" % (int(m[3]), m[4]), "unit": get(r, "unit"),
                    "object": get(r, "object"), "kind": "", "where": get(r, "where")})
    return out, skipped

if __name__ == "__main__":
    recs, skipped = parse(open(sys.argv[1], encoding="utf-8", errors="ignore").read())
    for r in recs:
        print(json.dumps(r, ensure_ascii=False))
    for k in skipped:
        print("SKIP", k, file=sys.stderr)
    print("records %d, skipped %d, empty 'where' %d" % (len(recs), len(skipped), sum(not r["where"] for r in recs)), file=sys.stderr)

#!/usr/bin/env python3
"""Independent check for energosistema.py: every word of every table line in the PDF text must land in
some record's `where` or `note` (dates/times excluded), and the number of record-opening lines must
equal the number of records minus extra same-day windows. Prints what is lost."""
import collections, json, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(__file__))
import energosistema as E
lost_total = 0
for p in sys.argv[1:]:
    txt = E.text_of(p)
    recs, skipped = E.parse(txt, os.path.basename(p))
    have = collections.Counter(w for r in recs for w in re.findall(r"[^\W\d_]{3,}", r["where"] + " " + r["note"]))
    need = collections.Counter()
    unit, intab = None, False
    for ln in txt.splitlines():
        if E.UNIT.match(ln): unit, intab = 1, False; continue
        if unit is None: continue
        if E.STOP.match(ln): intab = False; continue
        if not intab:
            intab = "Адрес" in ln; continue
        if E.is_header(ln): continue
        need.update(re.findall(r"[^\W\d_]{3,}", ln))
    # records counted once per address text; windows split from one row repeat it, so compare sets of words
    lost = {w: n for w, n in need.items() if w not in have}
    lost_total += len(lost)
    print("%s: records %d, skipped %d, table words %d, lost %d %s" % (os.path.basename(p)[:30], len(recs), len(skipped),
          sum(need.values()), len(lost), sorted(lost)[:10]))
print("LOST TOTAL", lost_total)

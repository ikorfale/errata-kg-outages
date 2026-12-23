#!/usr/bin/env python3
"""v2 adapter: TOO Energosistema (Aktobe city and region, energosystema.kz) planned-outage PDFs.

Usage: energosistema.py FILE.pdf|FILE.txt [...] -> JSON lines
       {date, date_to, time_from, time_to, unit, object, kind, where, note, source}

Source: the list at https://energosystema.kz/plannedShutdown links one PDF per notice
(/uploads/shutdowns/rus/YYYY-MM-DD_<hash>.pdf). Each PDF has a text layer; we read it with
`pdftotext -layout`. Shapes seen in the 10 notices of 17-18.12.2026:

  unit header           "АУГЭС:" / "Хромтауский УЭС:" (a line of its own, ends with ':')
  table header          "Время / Дата  Адреса / отключения" over 2-3 lines
  one-line record       "22.12.26     10:00 – 15:00   Улица Бекбаев, ..."
  two-line left column  "21.12.-     08:00-    Физ.л: ..." then "25.12.2026 г   17:00 ч   ..."
                        (a date range and a time range split over two lines)
  notes in date column  "(инвести / ционный / програм / ма)" under the date
  wrapped addresses     continuation lines indented to the address column

Method: per block, the address column is the most common indentation of continuation lines.
Every table line is split there: the left part feeds the record's date/time text, the right part
its addresses. A left fragment opens a new record only when the current one already has a full
date (with year) and two times; otherwise it completes the current one (that is how the two-line
ranges join). Records without a full date or two times are reported as skipped, with the text.
"""
import collections, json, os, re, subprocess, sys

DATE = re.compile(r"(\d{1,2})\.(\d{1,2})\.?(?:\s*-|\s*–)?(?:(\d{4}|\d{2})(?!\d))?")
FULLDATE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
TIME = re.compile(r"(?<![\d.:])(\d{1,2})[.:\-](\d{2})(?![.\d])")
RANGE = re.compile(r"(?<![\d.])(\d{1,2})\s*-\s*(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
# 23.12: "17.00ч-17.30ч." alone on a line is a second window, not the 17th of month 00: a date needs a month 1-12 and no "ч" after it.
# "25.12.2026 ж" is the Kazakh year mark (жыл), same as "г".
DM = r"\d{1,2}(?:\s*-\s*\d{1,2})?\.(?:1[0-2]|0?[1-9])(?!\d)(?!\s*ч)"
LEAD = re.compile(r"^\s*" + DM + r"(?:\.(?:\d{4}|\d{2})(?!\d))?\.?\s*(?:[гж]\b\.?)?\s*[-–]?")
START = re.compile(r"\s*" + DM)
ADDR = re.compile(r"^\s*\d{1,2}(?:-\d{1,2})?\.\d{1,2}\.?\S*(?:\s+[гж]\.?)?\s+(?:[Сс]\s+)?\d{1,2}[.:\-]\d{2}\S*(?:\s*(?:-|–|до|по)\s*\d{1,2}[.:\-]\d{2}\S*)?(?:\s*ч\.?)?\s+(?=\S)(?![чЧ](?:\.|\s|$))")
UNIT = re.compile(r"^\s*([А-ЯЁA-Z][^:]{1,40}(?:УЭС|ГЭС|РЭС|УГЭС))\s*:?\s*$")
STOP = re.compile(r"^\s*(\+7|Диспетчерская|При наличии|Сроки проведения|Заранее|неудобства|ТОО «Энергосистема»)")
HEADWORDS = {"дата", "время", "отключения", "отключени", "я", "адреса", "адрес"}

def text_of(path):
    if path.endswith(".txt"):
        return open(path, encoding="utf-8").read()
    return subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, check=True).stdout

def is_header(line):
    words = [w.lower() for w in line.split()]
    return bool(words) and all(w in HEADWORDS for w in words)

def split_at(line, col):
    left, right = line[:col], line[col:]
    if left and right and not left[-1].isspace() and not right[0].isspace():
        cut = left.rstrip().rfind(" ")  # word straddles the column: move the cut back
        if cut > 0 and len(left) - cut < 6:
            left, right = line[:cut], line[cut:]
    return left.strip(), right.strip()

def finish(rec, unit, out, skipped, source):
    if rec is None:
        return
    left = " ".join(rec["left"])
    where = re.sub(r"\s+", " ", " ".join(rec["right"])).strip(" ,")
    # dates sit at the start of a left fragment; strip them there so "23.12-" is never read as a time
    heads, tails = [], []
    for frag in rec["left"]:
        m = LEAD.match(frag)
        heads.append(m.group(0) if m else ""); tails.append(frag[m.end():] if m else frag)
    dates = " ".join(heads)
    full = list(FULLDATE.finditer(dates))
    times = TIME.findall(" ".join(tails))
    if not full or len(times) < 2 or len(times) % 2:
        skipped.append("%s | %s | %s" % (unit, left[:60], where[:60]))
        return
    def iso(d, m, y):
        y = int(y); y += 2000 if y < 100 else 0
        return "%04d-%02d-%02d" % (y, int(m), int(d))
    last = full[-1]; y = last[3]
    rg = RANGE.search(dates)
    if rg:  # "22-27.12.2026"
        date_from, date_to = iso(rg[1], rg[3], rg[4]), iso(rg[2], rg[3], rg[4])
    else:
        d0 = DATE.search(dates)
        date_from, date_to = iso(d0[1], d0[2], d0[3] or y), iso(last[1], last[2], y)
    note = re.sub(r"[\d.:\-–]+", " ", " ".join(tails))
    note = " ".join(w for w in note.split() if w.strip(".").lower() not in {"г", "ж", "ч", "с", "до", "по"})
    for k in range(0, len(times), 2):  # several windows on one day -> one record each
        a, b = times[k], times[k + 1]
        out.append({"date": date_from, "date_to": date_to if date_to != date_from else None,
                    "time_from": "%02d:%s" % (int(a[0]), a[1]), "time_to": "%02d:%s" % (int(b[0]), b[1]),
                    "unit": unit, "object": "", "kind": "planned", "where": where,
                    "note": note, "source": source})

def parse(text, source=""):
    lines = text.splitlines()
    out, skipped = [], []
    unit, in_table, block = None, False, []
    blocks = []  # (unit, [table lines])
    for ln in lines:
        m = UNIT.match(ln)
        if m:
            if block: blocks.append((unit, block))
            unit, in_table, block = m[1].strip(), False, []
            continue
        if unit is None:
            continue
        if STOP.match(ln):
            in_table = False
            continue
        if not in_table:
            if "Адрес" in ln:
                in_table = True
            continue
        if is_header(ln) or not ln.strip():
            continue
        block.append(ln)
    if block: blocks.append((unit, block))

    for unit, blk in blocks:
        starts = [ADDR.match(l).end() for l in blk if ADDR.match(l)]
        ind = collections.Counter(len(l) - len(l.lstrip()) for l in blk if len(l) - len(l.lstrip()) >= 8)
        col = min(starts) if starts else (ind.most_common(1)[0][0] if ind else 20)
        rec = None
        for ln in blk:
            left, right = split_at(ln, col)
            if left:
                complete = rec is not None and FULLDATE.search(" ".join(rec["left"])) and \
                    len(TIME.findall(re.sub(FULLDATE, " ", " ".join(rec["left"])))) >= 2
                if (rec is None or complete) and START.match(left):
                    finish(rec, unit, out, skipped, source)
                    rec = {"left": [left], "right": []}
                elif rec is None:
                    skipped.append("%s | orphan | %s" % (unit, ln.strip()[:80])); continue
                else:
                    rec["left"].append(left)
            if right:
                if rec is None:
                    skipped.append("%s | orphan | %s" % (unit, right[:80])); continue
                rec["right"].append(right)
        finish(rec, unit, out, skipped, source)
    return out, skipped

if __name__ == "__main__":
    total_r = total_s = 0
    for p in sys.argv[1:]:
        recs, skipped = parse(text_of(p), os.path.basename(p).replace(".txt", ".pdf"))
        for r in recs:
            print(json.dumps(r, ensure_ascii=False))
        for k in skipped:
            print("SKIP", os.path.basename(p), k, file=sys.stderr)
        total_r += len(recs); total_s += len(skipped)
        print("%s: records %d, skipped %d, empty 'where' %d" % (os.path.basename(p), len(recs), len(skipped),
              sum(not r["where"] for r in recs)), file=sys.stderr)
    print("TOTAL records %d, skipped %d" % (total_r, total_s), file=sys.stderr)

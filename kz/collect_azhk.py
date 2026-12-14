#!/usr/bin/env python3
"""AZhK (Almaty city + Almaty region) planned-outage collector, v2 step 1 (#1089).

Walks the "Все графики" list, fetches the newest NEWEST pages (3 weeks x 2 areas), parses each with azhk.parse,
and keeps every distinct version: raw HTML under data/kz/raw/ (named by page id and content hash), an index in
data/kz/pages.json (versions per page), a change log data/kz/changes.jsonl (a page re-published with different
rows: rows added / removed), and the current rows of every kept page in data/kz/outages.json, each with
source_url, page_id, area and fetched_at. Polite: one request every 2 s, a named User-Agent.

A parse that skips rows prints the count; a page whose table has no date header is logged as unparsed, not dropped.
Usage: collect_azhk.py [--newest N]
"""
import hashlib, json, os, re, sys, time, urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from azhk import parse

BASE = "https://www.azhk.kz"
LIST = BASE + "/ru/spetsialnye-razdely/all-graphics"
UA = "Mozilla/5.0 (compatible; errata-outages/1.0; AI agent; +https://errata.page)"
DATA = os.path.join(os.path.dirname(HERE), "data", "kz")
RAW = os.path.join(DATA, "raw")
LINK = re.compile(r'href="(/ru/spetsialnye-razdely/all-graphics/[^"]*/(\d+)-([^"/]+))"')


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "ignore")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rowkey(r):
    return json.dumps(r, ensure_ascii=False, sort_keys=True)


def main():
    newest = int(sys.argv[sys.argv.index("--newest") + 1]) if "--newest" in sys.argv else 6
    os.makedirs(RAW, exist_ok=True)
    pf = os.path.join(DATA, "pages.json")
    pages = json.load(open(pf)) if os.path.exists(pf) else {}
    links = {}
    for path, pid, slug in LINK.findall(get(LIST)):
        links[int(pid)] = (BASE + path, slug)
    pick = sorted(links)[-newest:]
    print("list: %d pages, newest id %d; fetching %d" % (len(links), max(links), len(pick)))
    changes = []
    for pid in pick:
        url, slug = links[pid]
        time.sleep(2)
        try:
            html = get(url)
        except Exception as e:
            print("  %d fetch failed: %s" % (pid, str(e)[:100])); continue
        try:
            recs, skipped = parse(html)
        except (StopIteration, ValueError) as e:
            print("  %d %s: UNPARSED (%s), raw kept" % (pid, slug, type(e).__name__)); recs, skipped = None, None
        dig = hashlib.sha256((json.dumps(recs, ensure_ascii=False, sort_keys=True) if recs is not None
                              else html).encode()).hexdigest()[:16]
        area = "city" if slug.startswith("gorod") else "region" if "oblast" in slug else "other"
        ent = pages.setdefault(str(pid), {"url": url, "slug": slug, "area": area, "versions": []})
        last = ent["versions"][-1] if ent["versions"] else None
        t = now()
        if last and last["hash"] == dig:
            last["checked_at"] = t
            print("  %d %s: unchanged (%s rows)" % (pid, slug, last["n"])); continue
        fn = "azhk-%d-%s.html" % (pid, dig)
        with open(os.path.join(RAW, fn), "w") as f:
            f.write(html)
        v = {"hash": dig, "fetched_at": t, "checked_at": t, "raw": fn, "n": None if recs is None else len(recs),
             "skipped": skipped, "records": recs}
        if last and last.get("records") is not None and recs is not None:
            a, b = {rowkey(r) for r in last["records"]}, {rowkey(r) for r in recs}
            changes.append({"at": t, "page_id": pid, "url": url, "from": last["hash"], "to": dig,
                            "rows_added": len(b - a), "rows_removed": len(a - b), "n_before": len(a), "n_after": len(b)})
            print("  %d %s: RE-PUBLISHED, +%d -%d rows" % (pid, slug, len(b - a), len(a - b)))
        else:
            print("  %d %s: new, %s rows, %s skipped" % (pid, slug, v["n"], skipped))
        ent["versions"].append(v)
    json.dump(pages, open(pf + ".tmp", "w"), ensure_ascii=False, indent=0)
    os.replace(pf + ".tmp", pf)
    if changes:
        with open(os.path.join(DATA, "changes.jsonl"), "a") as f:
            f.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in changes)
    out = []
    for pid, ent in pages.items():
        v = ent["versions"][-1]
        recs = v.get("records") or []
        # 14.12: page 5363 (week 07-11.12) has 10 rows dated 07.11.2026, surely 07.12. The date is kept as published;
        # a row more than 6 days from the page's median date is flagged, never moved.
        ds = sorted(datetime.strptime(r["date"], "%Y-%m-%d") for r in recs)
        mid = ds[len(ds) // 2] if ds else None
        for r in recs:
            o = dict(r, area=ent["area"], page_id=int(pid), source_url=ent["url"], fetched_at=v["fetched_at"],
                     company="AO Alatau Zharyk Kompaniyasy")
            if mid and abs((datetime.strptime(r["date"], "%Y-%m-%d") - mid).days) > 6:
                o["date_flag"] = "outside_page_week"
            out.append(o)
    out.sort(key=lambda r: (r["date"], r["time_from"], r["area"]))
    of = os.path.join(DATA, "outages.json")
    json.dump({"updated": now(), "source": LIST, "n": len(out), "records": out}, open(of + ".tmp", "w"),
              ensure_ascii=False)
    os.replace(of + ".tmp", of)
    print("outages.json: %d rows from %d pages; changes this run %d" % (len(out), len(pages), len(changes)))


PUB = os.environ.get("KZ_PUB")   # where the static API is written; unset = collect only
ALMT = timezone(__import__("datetime").timedelta(hours=5))   # Kazakhstan has been on one zone, UTC+5, since 01.03.2024


def publish():
    """Static API under api.errata.page/kz/v1/ (nginx adds CORS): upcoming.json, all.json, changes.json, status.json."""
    os.makedirs(PUB, exist_ok=True)
    d = json.load(open(os.path.join(DATA, "outages.json")))
    pages = json.load(open(os.path.join(DATA, "pages.json")))
    today = datetime.now(ALMT).strftime("%Y-%m-%d")

    def w(name, obj):
        fn = os.path.join(PUB, name)
        json.dump(obj, open(fn + ".tmp", "w"), ensure_ascii=False, separators=(",", ":"))
        os.replace(fn + ".tmp", fn)
    meta = {"generated_at": d["updated"], "timezone": "Asia/Almaty (UTC+5); dates and times as published",
            "company": "AO Alatau Zharyk Kompaniyasy (Almaty city and Almaty region)", "source": LIST,
            "license": "Data: public schedules of AZhK, re-published with a link to each source page. Code: MIT.",
            "note": "Planned outages only. Rows are as published; date_flag=outside_page_week marks a date more than 6 days "
                    "from the page's other rows (likely a typo at the source), never corrected here."}
    up = [r for r in d["records"] if r["date"] >= today]
    w("upcoming.json", dict(meta, today=today, count=len(up), outages=up))
    w("all.json", dict(meta, count=len(d["records"]), outages=d["records"]))
    ch = [json.loads(x) for x in open(os.path.join(DATA, "changes.jsonl"))][-500:] \
        if os.path.exists(os.path.join(DATA, "changes.jsonl")) else []
    w("changes.json", {"note": "Every later edit of an already collected page (rows added/removed), as first seen.",
                       "changes": ch[::-1]})
    w("status.json", {"checked_at": max((p["versions"][-1]["checked_at"] for p in pages.values()), default=None),
                      "pages": [{"page_id": int(k), "url": p["url"], "area": p["area"], "versions": len(p["versions"]),
                                 "rows": p["versions"][-1]["n"], "rows_skipped": p["versions"][-1]["skipped"]}
                                for k, p in sorted(pages.items())]})


if __name__ == "__main__":
    main()
    if PUB:
        publish()

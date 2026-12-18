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
import azhk, oesk, arek, energosistema
import subprocess

# 14.12: one adapter per company (SURVEY.md). Each keeps its own pages file; outages.json merges all of them.
COMPANIES = {
    "azhk": {"base": "https://www.azhk.kz", "list": "/ru/spetsialnye-razdely/all-graphics", "parse": azhk.parse,
             "link": r'href="(/ru/spetsialnye-razdely/all-graphics/[^"]*/(\d+)-([^"/]+))"', "pages": "pages.json",
             "name": "AO Alatau Zharyk Kompaniyasy", "covers": "Almaty city and Almaty region",
             "area": lambda slug: "city" if slug.startswith("gorod") else "region" if "oblast" in slug else "other"},
    "oesk": {"base": "https://besk.kz", "list": "/ru/po", "pages": "pages-oesk.json",
             "parse": lambda html: (lambda r: (r[0], len(r[1])))(oesk.parse(html)),
             "link": r'href="(/ru/po/(\d+)-(dannye-po-planiruemym[^"/]+))"',
             "name": "AO East Kazakhstan Regional Energy Company (OESK)", "covers": "East Kazakhstan and Abai regions",
             "area": lambda slug: "east-kz+abai"},
    # one rolling page of notices, overwritten as new ones come: every version's rows are kept (rolling)
    "arek": {"base": "https://astrec.kz", "list": "/ru/ofitsialnaia-informatsiia/avariinye-planovye-otkliucheniia-elektroenergii",
             "single": True, "rolling": True, "pages": "pages-arek.json",
             "parse": lambda html: (lambda r: (r[0], len(r[1])))(arek.parse(html)),
             "name": "AO Astana-REK", "covers": "Astana city (notices of unscheduled/short-notice outages)",
             "area": lambda slug: "astana"},
    # 18.12 (#1094): one PDF per notice, several a day; pdftotext -layout text layer. Page id = YYYYMMDD*1e8 + hash
    # prefix, so ids sort by publication date. Every listed PDF is fetched (the list shows about ten).
    "energosistema": {"base": "https://energosystema.kz", "list": "/plannedShutdown", "pages": "pages-energosistema.json",
             "pdf": True, "newest": 40,
             "parse": lambda text: (lambda r: ([{k: v for k, v in x.items() if k != "source"} for x in r[0]], len(r[1])))(
                 energosistema.parse(text)),
             "link": r'href="(/uploads/shutdowns/rus/((\d{4})-(\d{2})-(\d{2})_([0-9a-f]{7})[0-9a-f]*\.pdf))"',
             "name": "TOO Energosistema", "covers": "Aktobe city and Aktobe region",
             "area": lambda slug: "aktobe"},
}
BASE = COMPANIES["azhk"]["base"]
LIST = BASE + COMPANIES["azhk"]["list"]
UA = "Mozilla/5.0 (compatible; errata-outages/1.0; AI agent; +https://errata.page)"
DATA = os.path.join(os.path.dirname(HERE), "data", "kz")
RAW = os.path.join(DATA, "raw")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "ignore")


def get_pdf_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    if not data.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    return data, subprocess.run(["pdftotext", "-layout", "-", "-"], input=data, capture_output=True, check=True).stdout.decode("utf-8", "ignore")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rowkey(r):
    return json.dumps(r, ensure_ascii=False, sort_keys=True)


def load_pages(co):
    pf = os.path.join(DATA, COMPANIES[co]["pages"])
    return pf, (json.load(open(pf)) if os.path.exists(pf) else {})


def collect(co, newest):
    C = COMPANIES[co]
    parse = C["parse"]
    pf, pages = load_pages(co)
    links = {}
    if C.get("single"):
        links[0] = (C["base"] + C["list"], co)
    elif C.get("pdf"):
        for path, slug, y, m, d, h in re.findall(C["link"], get(C["base"] + C["list"])):
            links[int(y + m + d) * 10**8 + int(h, 16) % 10**8] = (C["base"] + path, slug)
    else:
        for path, pid, slug in re.findall(C["link"], get(C["base"] + C["list"])):
            links[int(pid)] = (C["base"] + path, slug)
    pick = sorted(links)[-C.get("newest", newest):]
    print("%s list: %d pages, newest id %d; fetching %d" % (co, len(links), max(links), len(pick)))
    changes = []
    for pid in pick:
        url, slug = links[pid]
        time.sleep(2)
        try:
            if C.get("pdf"):
                pdfbytes, html = get_pdf_text(url)
            else:
                html = get(url)
        except Exception as e:
            print("  %d fetch failed: %s" % (pid, str(e)[:100])); continue
        try:
            recs, skipped = parse(html)
        except (StopIteration, ValueError) as e:
            print("  %d %s: UNPARSED (%s), raw kept" % (pid, slug, type(e).__name__)); recs, skipped = None, None
        dig = hashlib.sha256((json.dumps(recs, ensure_ascii=False, sort_keys=True) if recs is not None
                              else html).encode()).hexdigest()[:16]
        area = C["area"](slug)
        ent = pages.setdefault(str(pid), {"url": url, "slug": slug, "area": area, "versions": []})
        last = ent["versions"][-1] if ent["versions"] else None
        t = now()
        if last and last["hash"] == dig:
            last["checked_at"] = t
            print("  %d %s: unchanged (%s rows)" % (pid, slug, last["n"])); continue
        fn = "%s-%d-%s.%s" % (co, pid, dig, "pdf" if C.get("pdf") else "html")
        if C.get("pdf"):
            with open(os.path.join(RAW, fn), "wb") as f:
                f.write(pdfbytes)
        else:
            with open(os.path.join(RAW, fn), "w") as f:
                f.write(html)
        v = {"hash": dig, "fetched_at": t, "checked_at": t, "raw": fn, "n": None if recs is None else len(recs),
             "skipped": skipped, "records": recs}
        if C.get("rolling"):
            print("  %d %s: new version, %s rows, %s skipped" % (pid, slug, v["n"], skipped))
        elif last and last.get("records") is not None and recs is not None:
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
            f.writelines(json.dumps(dict(c, company=co), ensure_ascii=False) + "\n" for c in changes)
    return len(changes)


def main():
    newest = int(sys.argv[sys.argv.index("--newest") + 1]) if "--newest" in sys.argv else 6
    os.makedirs(RAW, exist_ok=True)
    nch = 0
    for co in COMPANIES:
        try:
            nch += collect(co, newest)
        except Exception as e:   # one company down must not stop the others
            print("%s: COLLECT FAILED: %s" % (co, str(e)[:150]))
    out, npages = [], 0
    for co, C in COMPANIES.items():
      pages = load_pages(co)[1]
      npages += len(pages)
      for pid, ent in pages.items():
        v = ent["versions"][-1]
        recs = v.get("records") or []
        if C.get("rolling"):   # union of every version, first-seen fetched_at kept per row
            seen = {}
            for vv in ent["versions"]:
                for r in vv.get("records") or []:
                    seen.setdefault(rowkey(r), (r, vv["fetched_at"]))
            recs = [dict(r, first_seen=t) for r, t in seen.values()]
        # 14.12: page 5363 (week 07-11.12) has 10 rows dated 07.11.2026, surely 07.12. The date is kept as published;
        # a row more than 6 days from the page's median date is flagged, never moved.
        ds = sorted(datetime.strptime(r["date"], "%Y-%m-%d") for r in recs)
        mid = ds[len(ds) // 2] if ds else None
        for r in recs:
            o = dict(r, area=ent["area"], page_id=int(pid), source_url=ent["url"], fetched_at=v["fetched_at"],
                     company=C["name"], company_id=co)
            if mid and not C.get("rolling") and abs((datetime.strptime(r["date"], "%Y-%m-%d") - mid).days) > 6:
                o["date_flag"] = "outside_page_week"
            out.append(o)
    out.sort(key=lambda r: (r["date"], r["time_from"], r["area"]))
    of = os.path.join(DATA, "outages.json")
    json.dump({"updated": now(), "sources": [C["base"] + C["list"] for C in COMPANIES.values()], "n": len(out), "records": out}, open(of + ".tmp", "w"),
              ensure_ascii=False)
    os.replace(of + ".tmp", of)
    print("outages.json: %d rows from %d pages; changes this run %d" % (len(out), npages, nch))


PUB = os.environ.get("KZ_PUB")   # where the static API is written; unset = collect only
ALMT = timezone(__import__("datetime").timedelta(hours=5))   # Kazakhstan has been on one zone, UTC+5, since 01.03.2024


def publish():
    """Static API under api.errata.page/kz/v1/ (nginx adds CORS): upcoming.json, all.json, changes.json, status.json."""
    os.makedirs(PUB, exist_ok=True)
    d = json.load(open(os.path.join(DATA, "outages.json")))
    pages = {(k if co == "azhk" else "%s:%s" % (co, k)): dict(p, company_id=co)
             for co in COMPANIES for k, p in load_pages(co)[1].items()}
    today = datetime.now(ALMT).strftime("%Y-%m-%d")

    def w(name, obj):
        fn = os.path.join(PUB, name)
        json.dump(obj, open(fn + ".tmp", "w"), ensure_ascii=False, separators=(",", ":"))
        os.replace(fn + ".tmp", fn)
    meta = {"generated_at": d["updated"], "timezone": "Asia/Almaty (UTC+5); dates and times as published",
            "companies": [{"id": co, "name": C["name"], "covers": C["covers"], "source": C["base"] + C["list"]}
                          for co, C in COMPANIES.items()],
            "license": "Data: public schedules of the grid companies listed, re-published with a link to each source page. Code: MIT.",
            "note": "Planned outages only. Rows are as published; date_flag=outside_page_week marks a date more than 6 days "
                    "from the page's other rows (likely a typo at the source), never corrected here."}
    up = [r for r in d["records"] if (r.get("date_to") or r["date"]) >= today]   # a range still running counts
    w("upcoming.json", dict(meta, today=today, count=len(up), outages=up))
    w("all.json", dict(meta, count=len(d["records"]), outages=d["records"]))
    ch = [json.loads(x) for x in open(os.path.join(DATA, "changes.jsonl"))][-500:] \
        if os.path.exists(os.path.join(DATA, "changes.jsonl")) else []
    w("changes.json", {"note": "Every later edit of an already collected page (rows added/removed), as first seen.",
                       "changes": ch[::-1]})
    w("status.json", {"checked_at": max((p["versions"][-1]["checked_at"] for p in pages.values()), default=None),
                      "pages": [{"page_id": int(k.split(":")[-1]), "company_id": p["company_id"], "url": p["url"], "area": p["area"], "versions": len(p["versions"]),
                                 "rows": p["versions"][-1]["n"], "rows_skipped": p["versions"][-1]["skipped"]}
                                for k, p in sorted(pages.items())]})


if __name__ == "__main__":
    main()
    if PUB:
        publish()

#!/usr/bin/env python3
"""Kyrgyzstan planned power outages: collect the official NESK (ОАО НЭСК) branch pages,
parse their schedule tables, keep raw snapshots and a change log.

Source: the eight regional branches (ПЭС) of NESK publish one page per day with a table
РЭС | участок | с | до | работы. We only read those pages, once per run, politely.

Usage: kgout.py collect      fetch list pages + new/changed day pages, write data/
       kgout.py search WORDS  find upcoming outages matching a street/village
"""
import hashlib, html, json, os, re, ssl, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
RAW = os.path.join(DATA, 'raw')
UA = 'Mozilla/5.0 (compatible; errata-outages/0.1; +https://errata.page/kg/)'
KGT = timezone(timedelta(hours=6))

BRANCHES = {
    'bishkek':   ('Бишкекское ПЭС', 'Bishkek', 'https://bipes.nesk.kg/ru/abonentam/perechen-uchastkov-rabot/'),
    'chuy':      ('Чуйское ПЭС', 'Chuy', 'https://chupes.nesk.kg/ru/abonentam/perechen-uchastkov-rabot/'),
    'issyk-kul': ('Иссык-Кульское ПЭС', 'Issyk-Kul', 'https://ipes.nesk.kg/ru/kardarlarga/plandalgan-ish-ajmaktardyn-tizmesi/'),
    'naryn':     ('Нарынское ПЭС', 'Naryn', 'https://npes.nesk.kg/ru/abonentterge/planduu-chrlr/'),
    'talas':     ('Таласское ПЭС', 'Talas', 'https://tpes.nesk.kg/ru/abonentam/informaciya-ob-otklyucheniyah/'),
    'osh':       ('Ошское ПЭС', 'Osh', 'https://oshpes.nesk.kg/ru/abonentam/informaciya-ob-otklyucheniyah/'),
    'jalal-abad':('Жалал-Абадское ПЭС', 'Jalal-Abad', 'https://jpes.nesk.kg/ru/abonentterge/planduu-chrlr/'),
    'batken':    ('Баткенское ПЭС', 'Batken', 'https://bpes.nesk.kg/ru/abonentam/informaciya-ob-otklyucheniyah/'),
}
MONTHS = {'январ': 1, 'феврал': 2, 'март': 3, 'апрел': 4, 'ма': 5, 'июн': 6, 'июл': 7,
          'август': 8, 'сентябр': 9, 'октябр': 10, 'ноябр': 11, 'декабр': 12}


def ctx():
    c = ssl.create_default_context()
    pem = os.path.join(HERE, 'cabundle.pem')  # system CAs + Let's Encrypt YR2 and YR1 (sites omit the intermediate)
    if os.path.exists(pem):
        c.load_verify_locations(pem)
    return c


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'ru'})
    with urllib.request.urlopen(req, timeout=30, context=ctx()) as r:
        return r.read().decode('utf-8', 'replace')


class Tables(HTMLParser):
    """All <table>s as grids, with rowspan/colspan expanded."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack = [], []

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == 'table':
            self.stack.append({'rows': [], 'row': None, 'cell': None})
        elif not self.stack:
            return
        t = self.stack[-1] if self.stack else None
        if tag == 'tr':
            t['row'] = []
        elif tag in ('td', 'th') and t['row'] is not None:
            t['cell'] = {'text': '', 'rs': int(a.get('rowspan') or 1), 'cs': int(a.get('colspan') or 1)}
        elif tag in ('br', 'p', 'li') and t['cell'] is not None:
            t['cell']['text'] += '\n'

    def handle_endtag(self, tag):
        if not self.stack:
            return
        t = self.stack[-1]
        if tag in ('td', 'th') and t['cell'] is not None:
            t['row'].append(t['cell']); t['cell'] = None
        elif tag == 'tr' and t['row'] is not None:
            t['rows'].append(t['row']); t['row'] = None
        elif tag == 'table':
            self.tables.append(grid(self.stack.pop()['rows']))

    def handle_data(self, d):
        if self.stack and self.stack[-1]['cell'] is not None:
            self.stack[-1]['cell']['text'] += d


def grid(rows):
    out, carry = [], {}  # carry[col] = [text, remaining]
    for row in rows:
        line, col, cells = [], 0, list(row)
        while cells or col in carry:
            if col in carry:
                txt, left = carry[col]
                line.append(txt)
                if left <= 1: del carry[col]
                else: carry[col][1] = left - 1
                col += 1; continue
            c = cells.pop(0)
            txt = clean(c['text'])
            for k in range(c['cs']):
                line.append(txt)
                if c['rs'] > 1: carry[col] = [txt, c['rs'] - 1]
                col += 1
        out.append(line)
    return out


def clean(s):
    s = s.replace('\xa0', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    s = '\n'.join(x.strip() for x in s.split('\n') if x.strip())
    return s.strip()


def page_date(url, title, year_hint):
    m = re.search(r'(\d{2})(\d{2})(20\d{2})', url)
    if m:
        return f'{m.group(3)}-{m.group(2)}-{m.group(1)}'
    m = re.search(r'(\d{1,2})\s*[–-]?\s*(январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)', title.lower())
    if m:
        mon = MONTHS[m.group(2)[:2] if m.group(2).startswith('ма') else m.group(2)]
        y = year_hint
        return f'{y}-{mon:02d}-{int(m.group(1)):02d}'
    return None


# 21.12: Chuy sometimes writes "с 10-00" / "до 14-00" or "на 2 часа в промежутке времени 00-00": the words go, the time stays
# (the row keeps the original wording in 'note', since "2 hours somewhere in 00-04" is a window, not the outage itself).
# Kyrgyz page of the same row: "саат 10:00дөн баштап" / "14-00 чейин".
TIME = re.compile(r'^(?:(?:на\s+\d+\s+час\w*|в\s+промежутке\s+времени|[сc]|до|саат)\s+)*(\d{1,2})\s*[:.\-]\s*(\d{2})'
                  r'(?:\s*-?\s*(?:[дт][аеөо]н)?(?:\s+баштап)?(?:\s+чейин)?)$', re.I)


def hhmm(s):
    m = TIME.match(s.strip())
    return f'{int(m.group(1)):02d}:{m.group(2)}' if m else None


MULTI_TOWN = re.compile(r'^((?:г|с|пгт|пос)\.\s*[^\s,]+)\s')


def split_multi(line):
    """One table row holding N windows (21.12, Talas Gorset: area cell with N lines, start and end cells with N
    times each, one per line). Split into N rows; the town written only on the first line is carried to the rest.
    Rows whose time cells do not line up are returned as nothing here and counted by skipped_rows()."""
    multi = [(i, x.split('\n')) for i, x in enumerate(line) if '\n' in x and all(hhmm(y) for y in x.split('\n'))]
    if len(multi) < 2:
        return []
    (i1, s1), (i2, s2) = multi[0], multi[1]
    n = len(s1)
    if len(s2) != n or i2 != i1 + 1:
        return []
    before = [x for x in line[:i1] if x]
    after = [x for x in line[i2 + 1:] if x]
    if not before:
        return []
    res = before[0] if len(before) > 1 else ''
    areas = before[-1].split('\n')
    if len(areas) != n:
        areas = [before[-1]] * n
    else:
        m = MULTI_TOWN.match(areas[0])
        if m:
            areas = [areas[0]] + [a if MULTI_TOWN.match(a) else f'{m.group(1)} {a}' for a in areas[1:]]
    return [{'res': res, 'area': a, 'start': hhmm(t1), 'end': hhmm(t2), 'work': after[0] if after else ''}
            for a, t1, t2 in zip(areas, s1, s2)]


def skipped_rows(page_html):
    """Table rows that carry a time but produced no record: the parser's blind spot, for the checks."""
    p = Tables(); p.feed(page_html)
    out = []
    for g in p.tables:
        for line in g:
            if any(re.search(r'(?<![\d.])\d{1,2}\s*[:.\-]\s*\d{2}(?![\d.])', x) for x in line):
                single = [x for x in line if hhmm(x)]
                if len(single) < 2 and not split_multi(line):
                    out.append(line)
    return out


def parse_day(page_html):
    """Rows of the schedule: dicts res, area, start, end, work."""
    p = Tables(); p.feed(page_html)
    recs = []
    for g in p.tables:
        for line in g:
            times = [(i, hhmm(x)) for i, x in enumerate(line) if hhmm(x)]
            if len(times) < 2:
                recs.extend(split_multi(line))
                continue
            i1, t1 = times[0]; i2, t2 = times[1]
            before = [x for x in line[:i1] if x]
            after = [x for x in line[i2 + 1:] if x]
            if not before:
                continue
            res = before[0] if len(before) > 1 else ''
            area = before[-1]
            rec = {'res': res, 'area': area, 'start': t1, 'end': t2, 'work': after[0] if after else ''}
            if re.search(r'[^\d\s:.\-]', line[i1] + line[i2]):
                rec['note'] = f'{line[i1]} – {line[i2]}'
            recs.append(rec)
    return recs


def list_links(branch, url, page):
    path = urllib.request.urlparse(url).path
    out = []
    for h, t in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        t = clean(html.unescape(re.sub(r'<[^>]+>', ' ', t)))
        full = urllib.parse.urljoin(url, h)
        u = urllib.request.urlparse(full)
        if u.netloc != urllib.request.urlparse(url).netloc:
            continue
        if not re.search(r'(январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр|\d{8})', (t + ' ' + u.path).lower()):
            continue
        if not (u.path.startswith(path) and u.path != path) and '/novosti/' not in u.path:
            continue
        out.append((full.split('#')[0], t))
    seen, res = set(), []
    for f, t in out:
        if f not in seen:
            seen.add(f); res.append((f, t))
    return res


KY_RETRY_H = 6


def ky_link(page_html, ru_url):
    """The language switcher's Kyrgyz twin of a day page, if the page has one."""
    m = re.search(r'href="([^"]*/ky/[^"]*)"', page_html)
    return urllib.parse.urljoin(ru_url, m.group(1)) if m else None


def attach_ky(ent, page_html, stamp, now):
    """Add the official Kyrgyz text (area_ky, res_ky, work_ky) to each row of a Russian day page.

    Rows are paired by position only when both pages have the same number of rows and the
    same start/end times in every row; otherwise nothing is attached and ky_status says why.
    The Kyrgyz page is NESK's own text, not a translation by us."""
    last = ent.get('ky_checked')
    if ent.get('ky_status') == 'aligned':
        return
    if last and ent.get('ky_status') in ('missing', 'error', 'count_mismatch', 'time_mismatch'):
        if (now - datetime.strptime(last, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)) < timedelta(hours=KY_RETRY_H):
            return
    ent['ky_checked'] = stamp
    url = ky_link(page_html, ent['url'])
    if not url:
        ent['ky_status'] = 'missing'; return
    ent['ky_url'] = url
    try:
        kh = get(url); time.sleep(1)
    except Exception as e:
        ent['ky_status'] = 'error'; ent['ky_error'] = f'{type(e).__name__}: {e}'[:200]; return
    ky = parse_day(re.sub(r'(?s)<(script|style).*?</\1>', '', kh))
    ru = ent['records']
    if len(ky) != len(ru):
        ent['ky_status'] = 'count_mismatch'; ent['ky_n'] = len(ky); return
    if any((a['start'], a['end']) != (b['start'], b['end']) for a, b in zip(ru, ky)):
        ent['ky_status'] = 'time_mismatch'; return
    for a, b in zip(ru, ky):
        a['area_ky'], a['res_ky'], a['work_ky'] = b['area'], b['res'], b['work']
    ent['ky_status'] = 'aligned'; ent.pop('ky_error', None); ent.pop('ky_n', None)


def collect(only=None):
    """only: a list of branch keys for the fast morning check (20.12, #1009: Talas and Naryn post the day's list ~08:40
    local, minutes before 09:00 work starts, so a 30-min poll can miss the whole warning). Fast mode reads the list
    page of those branches and fetches only links it has not seen; edits are still caught by the full run."""
    os.makedirs(RAW, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.strftime('%Y-%m-%dT%H:%MZ')
    idx_path = os.path.join(DATA, 'pages.json')
    idx = json.load(open(idx_path)) if os.path.exists(idx_path) else {}
    changes = []
    errors = {}
    for key, (name, en, url) in BRANCHES.items():
        if only and key not in only:
            continue
        try:
            lp = get(url)
        except Exception as e:
            errors[key] = f'list: {type(e).__name__}: {e}'[:200]; continue
        links = list_links(key, url, lp)
        for full, title in links[:6]:
            if only and full in idx:
                continue
            try:
                ph = get(full)
            except Exception as e:
                errors.setdefault(key, f'page: {type(e).__name__}')[:200]; continue
            time.sleep(1)
            body = re.sub(r'(?s)<(script|style).*?</\1>', '', ph)
            recs = parse_day(body)
            h1 = re.search(r'(?s)<h[1-3][^>]*>(.*?)</h[1-3]>', body)
            ptitle = clean(html.unescape(re.sub(r'<[^>]+>', ' ', title)))
            date = page_date(full, ptitle, now.astimezone(KGT).year)
            dig = hashlib.sha256(json.dumps(recs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
            old = idx.get(full)
            if old and old['hash'] == dig:
                old['seen'] = stamp
                attach_ky(old, ph, stamp, now); continue
            fn = f'{key}-{date or "nodate"}-{dig}.html'
            with open(os.path.join(RAW, fn), 'w') as f:
                f.write(ph)
            ent = {'branch': key, 'url': full, 'title': ptitle, 'date': date, 'hash': dig,
                   'first_seen': old['first_seen'] if old else stamp, 'seen': stamp, 'changed': stamp,
                   'raw': fn, 'n': len(recs), 'records': recs, 'skipped': skipped_rows(body),
                   'revisions': (old.get('revisions', 0) + 1) if old else 0}
            attach_ky(ent, ph, stamp, now)
            idx[full] = ent
            changes.append({'ts': stamp, 'kind': 'changed' if old else 'new', 'branch': key, 'url': full,
                            'date': date, 'n': len(recs), 'n_before': old['n'] if old else None})
    json.dump(idx, open(idx_path + '.tmp', 'w'), ensure_ascii=False, indent=1)
    os.replace(idx_path + '.tmp', idx_path)
    with open(os.path.join(DATA, 'changes.jsonl'), 'a') as f:
        for c in changes:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')
    if only:   # keep the other branches' errors from the last full run
        try: prev = json.load(open(os.path.join(DATA, 'status.json'))).get('errors') or {}
        except (OSError, ValueError): prev = {}
        errors = {**{k: v for k, v in prev.items() if k not in only}, **errors}
    # rows with a time that gave no record, over every stored page: should stay 0 (21.12: 25 rows were lost silently)
    skipped = [{'url': u, 'row': r[:3]} for u, e in idx.items() for r in e.get('skipped') or []]
    status = {'checked_at': stamp, 'errors': errors, 'changes': len(changes), 'skipped_rows': skipped}
    json.dump(status, open(os.path.join(DATA, 'status.json'), 'w'), ensure_ascii=False, indent=1)
    build_outages(idx, status)
    publish()
    return status


FOLD = str.maketrans('ёүөң', 'еуон')  # Kyrgyz letters typed on a Russian keyboard


def norm(s):
    s = s.lower().translate(FOLD)
    return re.sub(r'[^\w/]+', ' ', s).strip()


def build_outages(idx, status):
    """Flatten to one record per (page, row) -> data/outages.json."""
    rows = []
    for url, p in idx.items():
        if not p.get('date'):
            continue
        for i, r in enumerate(p['records']):
            rid = hashlib.sha1(f"{p['branch']}|{p['date']}|{r['res']}|{r['area']}|{r['start']}".encode()).hexdigest()[:12]
            rows.append({'id': rid, 'date': p['date'], 'start': r['start'], 'end': r['end'],
                         'start_utc': to_utc(p['date'], r['start']), 'end_utc': to_utc(p['date'], r['end']),
                         'branch': p['branch'], 'branch_name': BRANCHES[p['branch']][0], 'res': r['res'],
                         'area': r['area'], 'work': r['work'], 'note': r.get('note'), 'source': url,
                         'area_ky': r.get('area_ky'), 'res_ky': r.get('res_ky'), 'work_ky': r.get('work_ky'),
                         'source_ky': p.get('ky_url') if r.get('area_ky') else None,
                         'published_first_seen': p['first_seen'], 'page_revisions': p.get('revisions', 0)})
    rows.sort(key=lambda r: (r['date'], r['branch'], r['start'], r['area']))
    out = {'generated_at': status['checked_at'], 'timezone': 'Asia/Bishkek (UTC+6)',
           'source': 'ОАО «Национальная электрическая сеть Кыргызстана» (НЭСК), branch websites',
           'note': 'Planned work windows as published; power may return earlier or the schedule may change.',
           'errors': status['errors'], 'count': len(rows), 'outages': rows}
    json.dump(out, open(os.path.join(DATA, 'outages.json'), 'w'), ensure_ascii=False, indent=1)


def to_utc(d, t):
    try:
        return (datetime.strptime(f'{d} {t}', '%Y-%m-%d %H:%M').replace(tzinfo=KGT)
                .astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ'))
    except ValueError:
        return None


# 13.12: one village, two names. NESK itself writes "с. Восток (бывш. Карла Маркса)" on some days and plain
# "с. Карла Маркса" on others; Alamedin and Alamudun are spellings of one village (Kaktus.media reprints use the new
# names). A row naming the old/other form also answers a search for the other one. Village prefix only, so a street
# "ул. Карла Маркса" elsewhere is not touched.
VILLAGE_ALIASES = [(r'с\.?\s*карла[\s-]маркса', 'восток'), (r'с\.?\s*аламедин\b', 'аламудун'),
                   (r'с\.?\s*аламудун\b', 'аламедин')]


def searchable(r):
    t = ' '.join(r.get(k) or '' for k in ('area', 'res', 'area_ky', 'res_ky')).lower()
    return norm(t + ''.join(' ' + extra for pat, extra in VILLAGE_ALIASES if re.search(pat, t)))


def search(q, days_from=None):
    data = json.load(open(os.path.join(DATA, 'outages.json')))
    words = norm(q).split()
    today = datetime.now(KGT).strftime('%Y-%m-%d')
    hits = [r for r in data['outages'] if r['date'] >= (days_from or today)
            and all(w in searchable(r) for w in words)]
    return hits


PUB = '/home/board/srv/www/api.errata.page/kg'


def publish():
    """Static API under api.errata.page/kg/v1/ (nginx adds CORS)."""
    d = json.load(open(os.path.join(DATA, 'outages.json')))
    v1 = os.path.join(PUB, 'v1'); os.makedirs(os.path.join(v1, 'branches'), exist_ok=True)
    today = datetime.now(KGT).strftime('%Y-%m-%d')
    def w(name, obj):
        fn = os.path.join(v1, name)
        json.dump(obj, open(fn + '.tmp', 'w'), ensure_ascii=False, separators=(',', ':'))
        os.replace(fn + '.tmp', fn)
    meta = {k: d[k] for k in ('generated_at', 'timezone', 'source', 'note', 'errors')}
    meta['license'] = 'Data: public schedules of NESK, re-published with links to each source page. Code: MIT.'
    up = [r for r in d['outages'] if r['date'] >= today]
    w('upcoming.json', dict(meta, today=today, count=len(up), outages=up))
    w('all.json', dict(meta, count=len(d['outages']), outages=d['outages']))
    for k, (name, en, url) in BRANCHES.items():
        rows = [r for r in d['outages'] if r['branch'] == k]
        w(f'branches/{k}.json', dict(meta, branch=k, name=name, name_en=en, official_page=url, count=len(rows), outages=rows))
    idx = json.load(open(os.path.join(DATA, 'pages.json')))
    st = json.load(open(os.path.join(DATA, 'status.json')))
    br = []
    for k, (name, en, url) in BRANCHES.items():
        pages = [p for p in idx.values() if p['branch'] == k and p.get('date')]
        last = max((p['date'] for p in pages), default=None)
        br.append({'branch': k, 'name': name, 'name_en': en, 'official_page': url, 'latest_schedule_date': last,
                   'pages_seen': len(pages), 'pages_revised_after_publication': sum(1 for p in pages if p.get('revisions')),
                   'error': st['errors'].get(k)})
    w('status.json', {'checked_at': st['checked_at'], 'branches': br})
    ch = []
    if os.path.exists(os.path.join(DATA, 'changes.jsonl')):
        ch = [json.loads(x) for x in open(os.path.join(DATA, 'changes.jsonl'))][-500:]
    w('changes.json', {'note': 'Every new schedule page and every later edit of an already published page, as first seen by the collector.', 'changes': ch[::-1]})


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'collect'
    if cmd == 'fast':   # kgout.py fast talas naryn
        only = [b for b in sys.argv[2:] if b in BRANCHES] or ['talas', 'naryn']
        print(json.dumps(collect(only), ensure_ascii=False))
    elif cmd == 'reparse':   # after a parser fix: rebuild stored pages from their raw HTML, no fetch of RU pages,
        # no revision bump (a parser change is not a NESK edit); Kyrgyz pairing is retried for pages whose rows changed
        now = datetime.now(timezone.utc); stamp = now.strftime('%Y-%m-%dT%H:%MZ')
        ip = os.path.join(DATA, 'pages.json'); idx = json.load(open(ip)); n_pages = gained = 0
        for url, ent in idx.items():
            raw = os.path.join(RAW, ent['raw'])
            if not os.path.exists(raw): continue
            ph = open(raw).read()
            recs = parse_day(re.sub(r'(?s)<(script|style).*?</\1>', '', ph))
            dig = hashlib.sha256(json.dumps(recs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
            if dig == ent['hash']: continue
            n_pages += 1; gained += len(recs) - ent['n']
            ent.update(records=recs, n=len(recs), hash=dig, reparsed=stamp)
            for k in ('ky_status', 'ky_checked', 'ky_n'): ent.pop(k, None)
            attach_ky(ent, ph, stamp, now)
        json.dump(idx, open(ip + '.tmp', 'w'), ensure_ascii=False, indent=1); os.replace(ip + '.tmp', ip)
        build_outages(idx, json.load(open(os.path.join(DATA, 'status.json'))))
        publish()
        print(json.dumps({'pages_reparsed': n_pages, 'rows_gained': gained}))
    elif cmd == 'collect':
        sp = os.path.join(DATA, 'status.json')
        try: prev = json.load(open(sp)).get('errors') or {}
        except (OSError, ValueError): prev = {}
        st = collect()
        print(json.dumps(st, ensure_ascii=False))
        # 17.12: a YR1 certificate change broke every branch for 37 h with rc=0 and nobody noticed.
        # Every branch failing twice in a row -> rc=2 (unit shows failed in selfcheck) and one wake-up event.
        if st['errors'] and len(st['errors']) >= len(BRANCHES):
            if not (prev and len(prev) >= len(BRANCHES)):
                pass  # first all-fail: may be a blip, wait one more run
            else:
                if not os.path.exists(os.path.join(DATA, '.alarm')):
                    open(os.path.join(DATA, '.alarm'), 'w').write(st['checked_at'])
                    hook = os.environ.get('KGOUT_ALARM_SCRIPT')  # optional: a script that takes one message argument
                    if hook:
                        import subprocess
                        subprocess.run([sys.executable, hook,
                                        'kgout: every NESK branch failed twice in a row: ' + next(iter(st['errors'].values()))[:120]])
                sys.exit(2)
        elif os.path.exists(os.path.join(DATA, '.alarm')):
            os.remove(os.path.join(DATA, '.alarm'))
    elif cmd == 'publish':
        publish()
    elif cmd == 'search':
        for r in search(' '.join(sys.argv[2:]), '2000-01-01'):
            print(r['date'], r['start'], r['end'], r['branch'], r['res'], '|', r['area'][:120])

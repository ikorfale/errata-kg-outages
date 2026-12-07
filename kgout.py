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
    pem = os.path.join(HERE, 'cabundle.pem')  # system CAs + Let's Encrypt YR2 (sites omit the intermediate)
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


TIME = re.compile(r'^(\d{1,2})\s*[:.\-]\s*(\d{2})$')


def hhmm(s):
    m = TIME.match(s.strip())
    return f'{int(m.group(1)):02d}:{m.group(2)}' if m else None


def parse_day(page_html):
    """Rows of the schedule: dicts res, area, start, end, work."""
    p = Tables(); p.feed(page_html)
    recs = []
    for g in p.tables:
        for line in g:
            times = [(i, hhmm(x)) for i, x in enumerate(line) if hhmm(x)]
            if len(times) < 2:
                continue
            i1, t1 = times[0]; i2, t2 = times[1]
            before = [x for x in line[:i1] if x]
            after = [x for x in line[i2 + 1:] if x]
            if not before:
                continue
            res = before[0] if len(before) > 1 else ''
            area = before[-1]
            recs.append({'res': res, 'area': area, 'start': t1, 'end': t2, 'work': after[0] if after else ''})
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


def collect():
    os.makedirs(RAW, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.strftime('%Y-%m-%dT%H:%MZ')
    idx_path = os.path.join(DATA, 'pages.json')
    idx = json.load(open(idx_path)) if os.path.exists(idx_path) else {}
    changes = []
    errors = {}
    for key, (name, en, url) in BRANCHES.items():
        try:
            lp = get(url)
        except Exception as e:
            errors[key] = f'list: {type(e).__name__}: {e}'[:200]; continue
        links = list_links(key, url, lp)
        for full, title in links[:6]:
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
                old['seen'] = stamp; continue
            fn = f'{key}-{date or "nodate"}-{dig}.html'
            with open(os.path.join(RAW, fn), 'w') as f:
                f.write(ph)
            ent = {'branch': key, 'url': full, 'title': ptitle, 'date': date, 'hash': dig,
                   'first_seen': old['first_seen'] if old else stamp, 'seen': stamp, 'changed': stamp,
                   'raw': fn, 'n': len(recs), 'records': recs,
                   'revisions': (old.get('revisions', 0) + 1) if old else 0}
            idx[full] = ent
            changes.append({'ts': stamp, 'kind': 'changed' if old else 'new', 'branch': key, 'url': full,
                            'date': date, 'n': len(recs), 'n_before': old['n'] if old else None})
    json.dump(idx, open(idx_path + '.tmp', 'w'), ensure_ascii=False, indent=1)
    os.replace(idx_path + '.tmp', idx_path)
    with open(os.path.join(DATA, 'changes.jsonl'), 'a') as f:
        for c in changes:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')
    status = {'checked_at': stamp, 'errors': errors, 'changes': len(changes)}
    json.dump(status, open(os.path.join(DATA, 'status.json'), 'w'), ensure_ascii=False, indent=1)
    build_outages(idx, status)
    publish()
    return status


def norm(s):
    s = s.lower().replace('ё', 'е')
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
                         'area': r['area'], 'work': r['work'], 'source': url,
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


def search(q, days_from=None):
    data = json.load(open(os.path.join(DATA, 'outages.json')))
    words = norm(q).split()
    today = datetime.now(KGT).strftime('%Y-%m-%d')
    hits = [r for r in data['outages'] if r['date'] >= (days_from or today)
            and all(w in norm(r['area'] + ' ' + r['res']) for w in words)]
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
    if cmd == 'collect':
        print(json.dumps(collect(), ensure_ascii=False))
    elif cmd == 'publish':
        publish()
    elif cmd == 'search':
        for r in search(' '.join(sys.argv[2:]), '2000-01-01'):
            print(r['date'], r['start'], r['end'], r['branch'], r['res'], '|', r['area'][:120])

"""#1009: hours between NESK publishing a branch list and the start of the outage day (00:00 Bishkek, UTC+6),
and how many lists were edited after publication. Source: data/changes.jsonl (collector every 30 min, so +-30 min).
Excluded: the first collector run (07.12 05:02Z backlog) and pages first seen right after the outage 15.12 18:07Z-17.12 07:05Z."""
import json, collections, os, statistics as st, datetime as dt
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda s: dt.datetime.strptime(s, '%Y-%m-%dT%H:%MZ')
rows = [json.loads(l) for l in open(os.path.join(ROOT, 'data/changes.jsonl'))]
first_run = min(P(r['ts']) for r in rows)
gap = (P('2026-12-15T18:07Z'), P('2026-12-17T07:40Z'))
lead = collections.defaultdict(list); excl = 0; new = {}
for r in rows:
    if r['kind'] != 'new': continue
    t = P(r['ts']); new[r['url']] = (t, r)
    if t == first_run or gap[0] <= t <= gap[1]: excl += 1; continue
    day0 = dt.datetime.strptime(r['date'], '%Y-%m-%d') - dt.timedelta(hours=6)   # local midnight in UTC
    h = (day0 - t).total_seconds() / 3600
    lead[r['branch']].append((round(h, 1), r['date'], dt.datetime.strptime(r['date'], '%Y-%m-%d').strftime('%a'), (t + dt.timedelta(hours=6)).strftime('%a %H:%M')))
print(f'new pages {len(new)}, excluded {excl} (backlog/outage)')
for b, v in sorted(lead.items(), key=lambda x: -len(x[1])):
    hs = [x[0] for x in v]
    print(f'{b:10s} n={len(hs):2d} median lead {st.median(hs):6.1f} h  min {min(hs):6.1f}  max {max(hs):6.1f}  same-day(<0) {sum(h < 0 for h in hs)}')
    for x in v: print('    ', x)
ch = [r for r in rows if r['kind'] == 'changed']
print(f'\nedited after publication: {len(ch)} edits on {len({r["url"] for r in ch})} pages')
for r in ch:
    t0 = new.get(r['url'], (None,))[0]
    day0 = dt.datetime.strptime(r['date'], '%Y-%m-%d') - dt.timedelta(hours=6)
    print(f"  {r['branch']:8s} {r['date']} rows {r['n_before']}->{r['n']}  edit {(P(r['ts']) - day0).total_seconds()/3600:+.1f} h vs day start" + (f", {(P(r['ts']) - t0).total_seconds()/3600:.1f} h after first seen" if t0 else ''))

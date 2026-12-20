import sys, os, re, html, difflib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
def text(f):
    t = open(f, encoding='utf-8', errors='replace').read()
    t = re.sub(r'(?s)<(script|style).*?</\1>', '', t); t = re.sub(r'<t[dh][^>]*>', ' | ', t); t = re.sub(r'<tr[^>]*>|<br\s*/?>|</p>', '\n', t)
    t = html.unescape(re.sub(r'<[^>]+>', '', t)); return [l.strip() for l in t.splitlines() if l.strip()]
for grp in sys.argv[1:]:
    fs = sorted([f for f in os.listdir('data/raw') if f.startswith(grp)], key=lambda f: os.path.getmtime('data/raw/' + f))
    for a, b in zip(fs, fs[1:]):
        print('==', a, '->', b)
        for l in difflib.unified_diff(text('data/raw/' + a), text('data/raw/' + b), lineterm='', n=0):
            if not l.startswith(('---', '+++', '@@')): print('  ', l[:220])

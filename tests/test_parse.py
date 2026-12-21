"""Shapes of NESK rows the parser once missed (run: python3 tests/test_parse.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kgout

ROW = '<table><tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>Ремонтные работы</td></tr></table>'

# Talas Gorset 21.12.2026: three windows in one row, one per line, town only on the first line
talas = ROW.format('Горсеть', 'г. Талас ул. Советская, Водозабор<br>ул. Ломоносова, Москвиченко<br>ул. Ломоносова, Калинина',
                   '09-00<br>13-00<br>09-00', '13-00<br>17-00<br>17-00')
r = kgout.parse_day(talas)
assert [(x['area'], x['start'], x['end']) for x in r] == [
    ('г. Талас ул. Советская, Водозабор', '09:00', '13:00'),
    ('г. Талас ул. Ломоносова, Москвиченко', '13:00', '17:00'),
    ('г. Талас ул. Ломоносова, Калинина', '09:00', '17:00')], r
assert kgout.skipped_rows(talas) == []

# Chuy 05.12 / 07.12: words around the times; the wording is kept in 'note'
chuy = ROW.format('Кантский', 'г. Кант (ул. Пушкина)', 'на 2 часа в промежутке времени 00-00', '04-00')
r = kgout.parse_day(chuy)
assert (r[0]['start'], r[0]['end']) == ('00:00', '04:00') and 'на 2 часа' in r[0]['note'], r
assert kgout.parse_day(ROW.format('Кантский', 'с. Первомайская', 'в промежутке времени с 10-00', 'до 14-00'))[0]['start'] == '10:00'

# Kyrgyz page of the same row
assert kgout.hhmm('саат 10:00дөн баштап') == '10:00' and kgout.hhmm('14-00 чейин') == '14:00'
# addresses ending in numbers are not times
assert kgout.hhmm('ул. 12-30') is None
# a header carrying a date is not a skipped row
assert kgout.skipped_rows(ROW.format('Районы', 'Участки', 'В период\n30.11.2026', 'В период\n30.11.2026')) == []
print('ok')

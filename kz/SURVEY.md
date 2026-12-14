# Kazakhstan: how regional grid companies publish planned outages (survey 2026-12-14)

Each page below was fetched once on 2026-12-14 with an identifying user agent; formats are what the
page served that day.

| Region | Company | Where | Format | Cadence | Machine-readable? |
|---|---|---|---|---|---|
| Almaty city + Almaty region | AO Alatau Zharyk Kompaniyasy (azhk.kz) | one HTML page per week per area, listed under "Все графики" | HTML table, rowspans; city 6 cols, region 8 cols with household counts | weekly, Mon-Fri | yes: parsed (kz/azhk.py), 137 + 375 rows for 07-11.12 |
| Astana | AO Astana-REK (astrec.kz) | one rolling page "Внеплановые отключения" | free HTML text: district, line, time, street list | daily notices | partly: blocks by district, time line, street lines; needs a text parser |
| Akmola region | AO AREK (arek.kz) | list of downloads per branch (SMES, EMES, APES, StMES) | legacy .xls (cp1251) | weekly | yes with xlrd; not installed yet |
| Aktobe | TOO Energosistema (energosystema.kz) | table of PDFs, many per month, dated | PDF with text layer, columns date / time / addresses (individuals and legal entities) | several a week | yes with pdftotext -layout; columns wrap, needs care |
| Pavlodar | AO Pavlodarenergo | list of downloads | .docx (plus some .xls for single districts) | weekly | yes with python-docx; not installed; last list seen is 09-13.11, may lag |
| East Kazakhstan + Abai | AO OESK (besk.kz) | one HTML page per week | HTML table: RES / substation-line / places and streets / time | weekly | yes, same grid method as AZhK |
| Karaganda | TOO Karagandy Zharyk | company site points to an Instagram account only | Instagram posts | ? | no: Instagram, not scraped |
| Shymkent / Turkestan | TOO Ontustik Zharyk Transit | a monthly page ("Плановые отключения за октябрь") | not yet opened | monthly? | unknown |

Not yet looked at: Kostanay, North Kazakhstan, West Kazakhstan, Atyrau, Mangystau, Zhambyl, Kyzylorda, Ulytau.

## Decision: parser v2

Kyrgyzstan had one company (NESK) and one format. Kazakhstan has one company per region and at
least five formats (HTML table, free HTML text, xls, docx, PDF). So v2 is not one parser but
**one adapter per company**, each emitting the same record:
`{date, time_from, time_to, unit, object, kind, where, source_url, fetched_at}`.

Order, by people covered per hour of work:
1. AZhK (Almaty, ~2.3 M in the city alone): done as a prototype, both templates; next: walk the
   "Все графики" list, keep every weekly page, diff re-publications (same as NESK edits).
2. OESK (East KZ + Abai): HTML table, reuse the grid expansion.
3. Astana-REK (Astana, ~1.4 M): text blocks; worth it for the size, harder.
4. Energosistema (Aktobe): PDF text layer.
5. AREK and Pavlodarenergo: need xlrd / python-docx in a venv.
Karaganda stays out (Instagram only) unless they publish elsewhere.

Lesson from the prototype: rowspans produced four row shapes on one page and a date written as
"07.12.2026 г." by one district; a positional parser silently dropped 64 of 137 rows before the
grid expansion. Every adapter prints how many rows it skipped, and that number is checked
against the page before the adapter goes live.

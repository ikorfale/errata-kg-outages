"""Shapes of 22.12.2026 (Kazakh year mark, second window on its own line) plus shapes that must stay as they were. Run: python3 test_energosistema.py"""
import energosistema as E
H = "Кобдинский УЭС:\n  Дата        Время отключения     Адреса\n"
def rows(body): r, s = E.parse(H + body + "\n +7 (71341) 21-1-24\n"); return [(x["date"], x["date_to"], x["time_from"], x["time_to"], x["where"], x["note"]) for x in r], s
C = [
 ("Kazakh year mark", "25.12.2026 ж       10:00-17:00   с/о. Крупская, отделение. Копа", [("2026-12-25", None, "10:00", "17:00", "с/о. Крупская, отделение. Копа", "")]),
 ("second window on its own line", "26.12.26   12.30ч-13.00ч.   п.Талдысай\n           17.00ч-17.30ч.", [("2026-12-26", None, "12:30", "13:00", "п.Талдысай", ""), ("2026-12-26", None, "17:00", "17:30", "п.Талдысай", "")]),
 ("second window that looks like a date (10.10ч)", "26.12.26   08.30ч-09.00ч.   п.Талдысай\n           10.10ч-10.40ч.", [("2026-12-26", None, "08:30", "09:00", "п.Талдысай", ""), ("2026-12-26", None, "10:10", "10:40", "п.Талдысай", "")]),
 ("two dates stay two records", "26.12.2026   10:00-11:00   Улица А\n27.12.2026   12:00-13:00   Улица Б", [("2026-12-26", None, "10:00", "11:00", "Улица А", ""), ("2026-12-27", None, "12:00", "13:00", "Улица Б", "")]),
]
bad = 0
for n, body, want in C:
    got, sk = rows(body); ok = got == want and not sk; bad += not ok; print("PASS" if ok else "FAIL", n, "" if ok else (got, sk))
raise SystemExit(bool(bad))

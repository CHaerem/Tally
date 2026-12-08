"""Tally med oppdiktede data, for å se sidene uten ekte tall.

    DATA_DIR=/tmp/tally-demo PORT=8099 python3 demo.py

Fyller en tom database med en oppdiktet husholdning (alle navn og beløp er
funnet på) og starter tjenesten. Nekter å røre en database som har data.
"""

import datetime as dt
import sys

import banksync as bs


def seed():
    today = dt.datetime.now(bs.TZ).date()
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    with bs.tx() as con:
        if con.execute("SELECT 1 FROM accounts UNION SELECT 1 FROM holdings").fetchone():
            sys.exit("Databasen har data fra før. Demoen fyller bare en tom DATA_DIR.")
        for key, name, amount in (("demo-bruk", "Brukskonto", 31250.0), ("demo-spar", "Sparekonto", 111050.0)):
            con.execute("INSERT INTO accounts VALUES (?,?,?,?,?,?,?,?,?)",
                        (key, key, "demo", "Demobanken", name, "", "NOK", "", "{}"))
            for i in range(14, -1, -1):
                d = today if i == 0 else bs.add_months(today.replace(day=1), -i + 1) - dt.timedelta(days=1)
                step = 2500 if key == "demo-spar" else (i % 4) * 900
                con.execute("INSERT INTO balances VALUES (?,?,?,?,?,?)",
                            (key, d.isoformat() + "T12:00:00+00:00", "CLBD", amount - i * step, "NOK", d.isoformat()))
        for i in range(14, -1, -1):
            d = today if i == 0 else bs.add_months(today.replace(day=1), -i + 1) - dt.timedelta(days=1)
            for source, kind, value in (
                    ("Megleren", "ASK", 612400 - i * 14200 + (i % 3) * 2100),
                    ("Livselskapet", "Innskuddspensjon", 318900 - i * 6100),
                    ("Hjemme", "Leilighet, din andel", 2915000),
                    ("Demobanken", "Boliglån, din andel", -(1804300 + i * 3900))):
                con.execute("INSERT OR REPLACE INTO holdings VALUES (?,?,?,?,?,?,?)",
                            (d.isoformat(), source, kind, value, "NOK", "oppdiktet", now))
        for name, typ in (("Lønn", "inntekt"), ("Dagligvarer", "forbruk"), ("Bolig", "forbruk"),
                          ("Transport", "forbruk"), ("Strøm", "forbruk"), ("Abonnementer", "forbruk"),
                          ("Sparing", "sparing")):
            con.execute("INSERT OR IGNORE INTO categories VALUES (?,?)", (name, typ))
        for pattern, cat in (("arbeidsgiver", "Lønn"), ("matbutikk", "Dagligvarer"), ("felleskost|terminbeløp", "Bolig"),
                             ("kollektiv|lading", "Transport"), ("kraft", "Strøm"), ("strømming|mobil", "Abonnementer"),
                             ("fondssparing", "Sparing")):
            con.execute("INSERT INTO rules (pattern, category, priority, note, created_by, created_at, field) "
                        "VALUES (?,?,?,?,?,?,?)", (pattern, cat, 100, "demo", "demo", now, "any"))
        n = 0
        for back in range(13, -1, -1):
            first = bs.add_months(today.replace(day=1), -back)
            rows = [(12, 58400, "Arbeidsgiver AS lønn"), (15, -15000, "Fondssparing ASK"),
                    (1, -11800, "Terminbeløp boliglån"), (1, -4300, "Felleskostnader"),
                    (20, -1890 - (1240 if back == 1 else 0), "Kraftselskapet"), (5, -899, "Mobilabonnement"),
                    (5, -129, "Strømming film"), (8, -790, "Kollektiv månedskort"), (18, -640, "Lading bil")]
            rows += [(d, -(700 + (d * 37 + back * 53) % 600), "Matbutikk nærbutikken") for d in (2, 6, 9, 13, 17, 21, 24, 27)]
            if back == 1:
                rows += [(22, -6400, "Verksted dekkskift"), (23, -129, "Strømming film")]
            for day, amount, text in rows:
                date = first.replace(day=day)
                if date > today:
                    continue
                n += 1
                con.execute("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            ("demo-bruk", f"demo-{n}", date.isoformat(), date.isoformat(), float(amount), "NOK",
                             "BOOK", "", text, "{}", now))
    bs.change("goal", {"name": "1 mill. investert", "target": "1000000", "match": "^Megleren",
                        "target_date": f"{today.year + 3}-12-31"}, "demo")
    bs.change("goal", {"name": "Buffer", "target": "150000", "match": "Sparekonto"}, "demo")


if __name__ == "__main__":
    bs.os.makedirs(bs.DATA, exist_ok=True)
    bs.ensure_keys()
    bs.db().close()
    seed()
    print(f"Tally-demo med oppdiktede data på http://localhost:{bs.PORT}/", flush=True)
    bs.ThreadingHTTPServer(("", bs.PORT), bs.Handler).serve_forever()

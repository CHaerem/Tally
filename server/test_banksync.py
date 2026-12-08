"""Regresjonstester for banksync, uten nett og uten Enable Banking.

Kjøres av nix-bygget (pkgs/bank-sync/default.nix), så CI stopper en endring
som bryter dem. Lokalt: `python3 pkgs/bank-sync/test_banksync.py`.
"""

import importlib
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def tx(ref, amount, day, indicator="DBIT"):
    return {"entry_reference": ref, "transaction_amount": {"amount": str(amount), "currency": "NOK"},
            "credit_debit_indicator": indicator, "status": "BOOK", "booking_date": day}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self.dir.name
        sys.path.insert(0, os.environ.get("BANKSYNC_DIR", HERE))
        import banksync
        self.bs = importlib.reload(banksync)
        sys.path.pop(0)
        self.bs.db().close()
        self.bs.AUTO_VALUE = False
        # Én falsk bank: uid -> transaksjoner. Fornyelse gir ny uid, samme hash.
        self.bank = {}
        self.bs.api = self.fake_api

        # Ingen test skal nå Yahoo; de som trenger kurs, setter sin egen.
        def offline(*a, **k):
            raise OSError("ingen nett i testene")
        self.bs.fetch_price = self.bs.fetch_history = self.bs.search_symbol = offline

    def tearDown(self):
        self.dir.cleanup()

    def fake_api(self, method, url, body=None, query=None):
        uid = url.split("/")[2]
        if url.endswith("/balances"):
            return {"balances": [{"balance_type": "CLBD", "balance_amount": {"amount": "100", "currency": "NOK"}}]}
        if url.endswith("/transactions"):
            return {"transactions": self.bank[uid]}
        raise AssertionError(url)

    def session(self, sid, uid, hash_, txs):
        self.bank[uid] = txs
        self.bs.store_session("Testbank", {
            "session_id": sid,
            "accounts": [{"uid": uid, "identification_hash": hash_, "name": "Brukskonto"}],
            "access": {"valid_until": "2999-01-01T00:00:00+00:00"},
        })
        self.bs.fetch_all("test")

    def count(self, sql):
        con = self.bs.db()
        n = con.execute(sql).fetchone()[0]
        con.close()
        return n


class Fornyelse(Base):
    def test_ny_uid_samme_konto_gir_ikke_doble_transaksjoner(self):
        # Første samtykke, og så en fornyelse: Enable Banking gir kontoen ny
        # uid, men samme identification_hash. Én transaksjon overlapper.
        self.session("s1", "uid-1", "H", [tx("a1", 100, "2026-12-01")])
        self.session("s2", "uid-2", "H", [tx("a1", 100, "2026-12-01"), tx("a2", 50, "2026-12-03")])
        self.assertEqual(self.count("SELECT count(*) FROM accounts"), 1)
        self.assertEqual(self.count("SELECT count(*) FROM transactions"), 2)
        self.assertEqual(self.count("SELECT count(DISTINCT account) FROM transactions"), 1)
        self.assertEqual(self.count("SELECT count(DISTINCT account) FROM balances"), 1)
        # Bare det nye samtykket står igjen, med den nye uid-en.
        cfg = self.bs.load_config()
        self.assertEqual([s["session_id"] for s in cfg["sessions"]], ["s2"])
        self.assertEqual(cfg["sessions"][0]["accounts"][0]["uid"], "uid-2")

    def test_ulike_kontoer_holdes_fra_hverandre(self):
        self.session("s1", "uid-1", "H1", [tx("a1", 100, "2026-12-01")])
        self.bs.store_session("Annenbank", {
            "session_id": "s9", "accounts": [{"uid": "uid-9", "identification_hash": "H2"}],
            "access": {"valid_until": "2999-01-01T00:00:00+00:00"}})
        self.bank["uid-9"] = [tx("a1", 7, "2026-12-01")]
        self.bs.fetch_all("test")
        self.assertEqual(self.count("SELECT count(*) FROM accounts"), 2)
        self.assertEqual(self.count("SELECT count(*) FROM transactions"), 2)

    def test_nokkel_uten_hash(self):
        k = self.bs.account_key
        self.assertEqual(k({"uid": "u", "identification_hash": "X"}), "h:X")
        self.assertEqual(k({"uid": "u", "account_id": {"iban": "NO1"}}), "iban:NO1")
        self.assertEqual(k({"uid": "u"}), "uid:u")


class Bankgrenser(Base):
    def test_bank_som_bare_gir_540_dager(self):
        # Nordea 7. des. 2026: 422 WRONG_TRANSACTIONS_PERIOD for alt eldre
        # enn 540 dager, med tidligste lovlige dato i svaret.
        import datetime as dt
        today = dt.date.today()
        grense = today - dt.timedelta(days=540)
        asked = []
        orig = self.fake_api

        def api(method, url, body=None, query=None):
            if url.endswith("/transactions"):
                asked.append(query["date_from"])
                if dt.date.fromisoformat(query["date_from"]) < grense:
                    raise self.bs.ApiError(422, '{"error":"WRONG_TRANSACTIONS_PERIOD","detail":"date_from '
                                           f'must be on or after {grense.isoformat()}"}}')
            return orig(method, url, body, query)

        self.bs.api = api
        self.session("s1", "uid-1", "H", [tx("a1", 100, today.isoformat())])
        self.assertEqual(asked, [(today - dt.timedelta(days=730)).isoformat(), grense.isoformat()])
        self.assertEqual(self.count("SELECT count(*) FROM transactions"), 1)
        self.assertNotIn("error", self.bs.load_config()["sessions"][0])

    def test_en_konto_feiler_de_andre_lagres(self):
        self.bank["ok"] = [tx("a1", 1, "2026-12-01")]

        def api(method, url, body=None, query=None):
            if "/accounts/feil/" in url:
                raise self.bs.ApiError(500, "nede")
            return self.fake_api(method, url, body, query)

        self.bs.api = api
        self.bs.store_session("Testbank", {
            "session_id": "s1", "access": {"valid_until": "2999-01-01T00:00:00+00:00"},
            "accounts": [{"uid": "ok", "identification_hash": "A"}, {"uid": "feil", "identification_hash": "B"}]})
        self.bs.fetch_all("test")
        self.assertEqual(self.count("SELECT count(*) FROM transactions"), 1)
        s = self.bs.load_config()["sessions"][0]
        self.assertIn("1 av 2", s["error"])
        self.assertIn("last_fetch", s)


class Eier(Base):
    class H:
        def __init__(self, headers):
            self.headers = headers

    def test_bare_personer_far_oppsett(self):
        os.environ.pop("SETUP_FROM_ANY", None)
        self.assertTrue(self.bs.is_owner(self.H({"Tailscale-User-Login": "eier@example.com"})))
        # Taggede maskiner (setet, nodene) får ingen identitet fra proxyen.
        self.assertFalse(self.bs.is_owner(self.H({})))


class Opphav(Base):
    def test_skjema_fra_egen_side(self):
        so = self.bs.same_origin
        host = {"Host": "finance.eksempel.ts.net"}
        # Safari på telefonen 7. des. 2026: samme side, sendt med Sec-Fetch-Site.
        self.assertTrue(so({**host, "Sec-Fetch-Site": "same-origin", "Origin": "null"}))
        self.assertTrue(so({**host, "Origin": "https://finance.eksempel.ts.net"}))
        self.assertTrue(so(host))
        self.assertFalse(so({**host, "Sec-Fetch-Site": "cross-site", "Origin": "https://ond.example"}))
        self.assertFalse(so({**host, "Origin": "https://ond.example"}))
        self.assertFalse(so({**host, "Origin": "null"}))


class Runden(Base):
    def test_feilfort_rad_kan_slettes(self):
        con = self.bs.db()
        for kind in ("Bolig (50 %)", "Bolig (55 %)"):
            con.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?)",
                        ("2026-12-07", "Bolig", kind, 4e6, "NOK", "", "x"))
        con.commit()
        con.close()
        self.assertEqual(self.bs.delete_holding("2026-12-07", "Bolig", "Bolig (50 %)"), 1)
        self.assertEqual(self.count("SELECT count(*) FROM holdings"), 1)
        self.assertEqual(self.bs.delete_holding("2026-12-07", "Bolig", "finnes ikke"), 0)


class Verdsetting(Base):
    def test_andeler_ganger_kurs_og_lan_rulles_fram(self):
        import datetime as dt
        con = self.bs.db()
        now = dt.datetime.now(self.bs.TZ).date().isoformat()
        con.execute("INSERT INTO positions VALUES ('Megler','Fond A','TEST.IR',10,'',?,0)", (now,))
        con.execute("INSERT INTO positions VALUES ('Megler','Ukjent','FINNES.IKKE',1,'',?,0)", (now,))
        # Pensjon med fast innskudd: lagt inn for to måneder og to dager siden.
        then = self.bs.add_months(dt.date.fromisoformat(now), -2) - dt.timedelta(days=2)
        con.execute("INSERT INTO positions VALUES ('Liv','Pensjon','TEST.IR',100,'',?,247)",
                    (then.isoformat(),))
        # 120 000 i rest, 6 %, 2 010 i termin med 10 i gebyr: avdrag 1 400 første termin.
        start = (dt.datetime.now(self.bs.TZ).date().replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        con.execute("INSERT INTO loans VALUES ('Bank','Lån',120000,?,6,2010,10,'annuitet','','x')",
                    (start.isoformat(),))
        con.commit()
        con.close()

        def price(symbol):
            if symbol == "TEST.IR":
                return 123.5, "2026-12-04", "NOK"
            raise ValueError("ukjent symbol")
        self.bs.fetch_price = price
        errors = self.bs.value_all()
        self.assertEqual(len(errors), 1)  # én feil stopper ikke resten
        con = self.bs.db()
        rows = {r["kind"]: r["value"] for r in con.execute("SELECT * FROM holdings")}
        con.close()
        self.assertEqual(rows["Fond A"], 1235.0)
        self.assertEqual(rows["Pensjon"], round(100 * 123.5 + 2 * 247, 2))
        self.assertNotIn("Ukjent", rows)
        # Én hel måned har gått siden start: én termin.
        self.assertEqual(rows["Lån"], -118600.0)

    def test_nedbetalingsplan(self):
        import datetime as dt
        lb = self.bs.loan_balance
        # Ingen termin før en måned har gått.
        self.assertEqual(lb(1000, "2026-01-15", 5, 100, 0, "annuitet", dt.date(2026, 2, 14)), (1000, 0))
        # Serie: fast avdrag, renten påvirker ikke restgjelden.
        self.assertEqual(lb(1000, "2026-01-15", 5, 110, 10, "serie", dt.date(2026, 4, 15)), (700, 3))
        # Nedbetalt lån går ikke under null.
        self.assertEqual(lb(150, "2026-01-31", 0, 100, 0, "annuitet", dt.date(2026, 12, 31))[0], 0)
        # Månedsslutt: 31. januar gir termin 28. februar.
        self.assertEqual(lb(1000, "2026-01-31", 0, 100, 0, "annuitet", dt.date(2026, 2, 28)), (900, 1))


class Kategorier(Base):
    def put(self, account, id_, day, amount, cp="", text=""):
        con = self.bs.db()
        con.execute("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (account, id_, day, day, amount, "NOK", "BOOK", cp, text, "{}", "x"))
        con.commit()
        con.close()

    def test_egne_overforinger_er_ikke_forbruk(self):
        self.put("bank", "1", "2026-11-03", -500, "Matbutikk")
        self.put("kort", "2", "2026-11-05", -300, "Kafe")
        # Kortregningen betales fra banken og kommer inn på kortet dagen etter,
        # på tvers av månedsskiftet.
        self.put("bank", "3", "2026-11-30", -300, "", "Kredittkort")
        self.put("kort", "4", "2026-12-01", 300, "", "Innbetaling")
        self.put("bank", "5", "2026-11-25", 30000, "Arbeidsgiver", "Lønn")
        self.put("bank", "6", "2026-11-20", -2000, "", "Til Megler ASK")
        con = self.bs.db()
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('mat|kafe', 'Mat', 100)")
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('megler ask', 'Sparing', 100)")
        con.execute("INSERT INTO categories VALUES ('Sparing', 'sparing')")
        con.commit()
        s = self.bs.month_summary(con, "2026-11")
        con.close()
        self.assertEqual(s["totals"]["forbruk"], -800)  # 500 + 300, regningen telles ikke
        self.assertEqual(s["totals"]["overføring"], -300)
        self.assertEqual(s["totals"]["sparing"], -2000)
        self.assertEqual(s["totals"]["inntekt"], 30000)
        self.assertEqual(s["categories"]["Mat"]["count"], 2)
        self.assertEqual([u["id"] for u in s["uncategorized"]], ["5"])

    def test_overstyring_gar_foran_regel_og_logges(self):
        self.put("bank", "1", "2026-11-03", -500, "Matbutikk", "gave")
        con = self.bs.db()
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('mat', 'Mat', 100)")
        con.execute("INSERT INTO overrides VALUES ('bank', '1', 'Gaver', '', 'agent', 'x')")
        self.bs.log_event(con, "agent", "override", {"id": "1"})
        con.commit()
        t = self.bs.categorize(con, self.bs.load_transactions(con))[0]
        self.assertEqual((t["category"], t["category_reason"]), ("Gaver", "overstyrt"))
        # En regel kan gjelde bare ett felt.
        con.execute("DELETE FROM overrides")
        con.execute("INSERT INTO rules (pattern, category, priority, field) VALUES ('gave', 'Gaver', 1, 'counterparty')")
        t = self.bs.categorize(con, self.bs.load_transactions(con))[0]
        self.assertEqual(t["category"], "Mat")
        self.assertEqual(con.execute("SELECT actor FROM events").fetchone()[0], "agent")
        con.close()


class EgenDel(Kategorier):
    def test_felleskonto_med_andel_og_renter_fra_lanemodellen(self):
        self.put("bank", "1", "2026-11-03", -500, "Matbutikk")
        self.put("bank", "2", "2026-11-25", 30000, "Arbeidsgiver", "Lønn")
        self.put("felles", "3", "2026-11-02", 5000, "Partner", "Innskudd")
        self.put("felles", "4", "2026-11-04", -1000, "Matbutikk")
        self.put("felles", "5", "2026-11-15", -8000, "", "Overført til lån")
        con = self.bs.db()
        con.execute("INSERT INTO accounts (key, bank, name) VALUES ('felles', 'Testbank', 'Felles')")
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('mat', 'Mat', 100)")
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('til lån', 'Boliglån', 100)")
        con.execute("INSERT INTO rules (pattern, category, priority) VALUES ('partner', 'Partners andel', 100)")
        con.execute("INSERT INTO categories VALUES ('Boliglån', 'overføring')")
        con.execute("INSERT INTO facts VALUES ('felleskontoer', '[\"Felles\"]', '', 't', 'x')")
        con.execute("INSERT INTO facts VALUES ('boliglan.andel', '0.5', '', 't', 'x')")
        con.execute("INSERT INTO loans VALUES ('Bank', 'Boliglån', 1000000, '2026-10-15', 6, 7000, 0,"
                    " 'annuitet', '', 'x')")
        con.commit()
        s = self.bs.month_summary(con, "2026-11")
        con.close()
        # Husstandens tall står uendret ...
        self.assertEqual(s["totals"]["forbruk"], -1500)
        self.assertEqual(s["totals"]["inntekt"], 35000)
        # ... og eierens egen del ved siden av.
        own = s["own"]
        self.assertEqual(own["shared_accounts"], ["felles"])
        self.assertEqual(own["inntekt"], 30000)               # partnerens innskudd telles ikke
        self.assertEqual(own["loan_interest"][0]["interest"], -5000)  # 1 000 000 × 6 % / 12
        self.assertEqual(own["forbruk"], -500 - 500 - 5000)
        self.assertEqual(own["sparerate"], 0.8)


class Monstre(Kategorier):
    def test_fast_trekk_prisokning_og_uteblitt(self):
        import datetime as dt
        for i, (day, amt) in enumerate([("2026-07-05", -99), ("2026-08-05", -99),
                                         ("2026-09-05", -99), ("2026-10-05", -129)]):
            self.put("bank", f"s{i}", day, amt, "", f" Strømmetjeneste Notanr {i}74655")
        self.put("bank", "y1", "2025-09-20", -2480, "", "Avtalegiro til Forsikring Betalingsdato 20-09-2025")
        self.put("bank", "y2", "2026-09-21", -2480, "", "Avtalegiro til Forsikring Betalingsdato 21-09-2026")
        self.put("bank", "x", "2026-08-01", -500, "", "Engangskjøp")
        con = self.bs.db()
        rec = {r["merchant"]: r for r in self.bs.recurring(con, dt.date(2026, 12, 1))}
        con.close()
        m = rec["strømmetjeneste"]
        self.assertEqual((m["cadence"], m["count"], m["change_pct"]), ("månedlig", 4, 30.3))
        self.assertEqual(m["status"], "uteblitt")  # november-trekket kom aldri
        self.assertEqual(rec["avtalegiro til forsikring"]["cadence"], "årlig")
        self.assertNotIn("engangskjøp", rec)

    def test_avvik_og_formue(self):
        for i in range(20):
            self.put("bank", f"n{i}", f"2026-10-{i + 1:02d}", -100, "", f"Butikk {i % 3}")
        self.put("bank", "d1", "2026-11-03", -250, "", "Kafe Notanr 1")
        self.put("bank", "d2", "2026-11-04", -250, "", "Kafe Notanr 2")
        self.put("bank", "g", "2026-11-10", -35, "", "Termingebyr")
        self.put("bank", "big", "2026-11-12", -9000, "", "Butikk 1")
        con = self.bs.db()
        why = {(i["id"], i["why"]) for i in self.bs.anomalies(con, "2026-11")["items"]}
        self.assertIn(("d2", "dobbelt trekk"), why)
        self.assertIn(("g", "gebyr"), why)
        self.assertIn(("big", "uvanlig stort"), why)
        con.execute("INSERT INTO accounts (key, bank, name) VALUES ('bank', 'Testbank', 'Brukskonto')")
        con.execute("INSERT INTO balances VALUES ('bank', '2026-10-31T06:00:00', 'CLBD', 1000, 'NOK', '')")
        con.execute("INSERT INTO balances VALUES ('bank', '2026-10-31T06:00:00', 'ITAV', 1200, 'NOK', '')")
        con.execute("INSERT INTO holdings VALUES ('2026-10-15', 'Megler', 'Fond', 5000, 'NOK', '', 'x')")
        con.execute("INSERT INTO holdings VALUES ('2026-11-15', 'Megler', 'Fond', 6000, 'NOK', '', 'x')")
        nw = self.bs.net_worth(con, ["2026-10-31", "2026-11-30"])
        con.close()
        self.assertEqual([n["total"] for n in nw], [6000, 7000])  # CLBD foran ITAV


class Oppsett(Base):
    def test_offentlig_oppsett_lekker_ikke_privat_nokkel(self):
        self.bs.ensure_keys()
        with open(os.path.join(self.dir.name, "public.pem")) as f:
            pub = f.read()
        self.assertIn("PUBLIC KEY", pub)
        self.assertNotIn("PRIVATE", pub)


class Maal(Base):
    def test_framdrift_tempo_og_framskriving(self):
        import datetime as dt
        today = dt.date(2026, 12, 7)
        series = [((dt.date(2025, 12, 1) - dt.timedelta(days=1)).isoformat(), 100000.0)]
        series += [(f"2026-{m:02d}-28", 100000.0 + 10000 * m) for m in range(1, 12)]
        series.append((today.isoformat(), 220000.0))
        g = self.bs.goal_progress({"name": "Investert", "target": 1000000, "match": "",
                                   "target_date": "2030-12-31", "note": ""}, series, today)
        self.assertEqual(g["current"], 220000)
        self.assertEqual(g["remaining"], 780000)
        self.assertEqual(g["pace_12m"], 10000)  # fra 100 000 for et år siden
        self.assertEqual(g["months_to_target"], 78)
        self.assertEqual(g["projected_date"], "2033-06-07")
        self.assertEqual(g["needed_per_month"], round(780000 / 48, 2))

    def test_maal_teller_bare_delene_som_matcher(self):
        con = self.bs.db()
        con.execute("INSERT INTO holdings VALUES ('2026-11-15', 'Megler', 'ASK', 5000, 'NOK', '', 'x')")
        con.execute("INSERT INTO holdings VALUES ('2026-11-15', 'Bolig', 'Leilighet', 90000, 'NOK', '', 'x')")
        con.execute("INSERT INTO goals VALUES ('Investert', 10000, 'ASK', NULL, '', 'test', 'x')")
        con.commit()
        g = self.bs.goals_now(con)[0]
        con.close()
        self.assertEqual(g["current"], 5000)
        self.assertEqual(g["progress"], 0.5)


class Planlegger(Base):
    def test_manuell_henting_i_går_kveld_flytter_ikke_morgenhentingen(self):
        tz = self.bs.TZ
        at = lambda d, h, m=0: self.bs.dt.datetime(2026, 12, d, h, m, tzinfo=tz)  # noqa: E731
        kveld = at(7, 18, 41).astimezone(self.bs.dt.timezone.utc).isoformat()
        self.assertFalse(self.bs.daily_due(kveld, at(8, 5, 50)))   # før FETCH_HOUR
        self.assertTrue(self.bs.daily_due(kveld, at(8, 6, 1)))     # morgenen etter
        self.assertTrue(self.bs.daily_due(None, at(8, 6, 1)))
        self.assertFalse(self.bs.daily_due(at(8, 6, 1).isoformat(), at(8, 18, 0)))  # gjort i dag
        # kjørt i natt før kl. 6 teller ikke som dagens
        self.assertTrue(self.bs.daily_due(at(8, 2, 0).isoformat(), at(8, 6, 5)))


class Overlapp(Base):
    def test_samme_papir_i_positions_og_hovedboka_varsles_selv_med_ulikt_kontonavn(self):
        bs = self.bs
        now = bs.dt.datetime.now(bs.dt.timezone.utc).isoformat()
        with bs.tx() as con:
            bs.insert_events(con, [
                {"date": "2025-01-02", "account": "Megler ASK", "type": "BUY", "isin": "NO0000000001",
                 "name": "Fond A", "units": 10, "amount": -1000, "source": "t", "ext_id": "1"}], "test")
            con.execute("INSERT INTO positions VALUES ('Megler','ASK: Fond A','',10,'',?,0)", (now,))
            con.execute("INSERT INTO positions VALUES ('Liv','Pensjon','TEST.IR',100,'',?,0)", (now,))
        con = bs.db()
        try:
            msgs = [w["message"] for w in bs.portfolio_now(con)["warnings"]]
        finally:
            con.close()
        self.assertTrue(any("«Megler ASK: Fond A»" in m and "dobbelt" in m for m in msgs), msgs)
        self.assertFalse(any("Pensjon" in m for m in msgs))


class Avslutning(Base):
    def test_slettet_andel_fores_ikke_videre_i_formuen(self):
        bs = self.bs
        today = bs.dt.datetime.now(bs.TZ).date()
        yday = (today - bs.dt.timedelta(days=1)).isoformat()
        with bs.tx() as con:
            for d in (yday, today.isoformat()):
                con.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?)",
                            (d, "Megler", "ASK: Fond A", 500, "NOK", "auto: test", "x"))
            bs.close_holding(con, "Megler", "ASK: Fond A", "auto: positions slettet")
            bs.close_holding(con, "Finnes", "ikke", "auto: positions slettet")
        later = (today + bs.dt.timedelta(days=30)).isoformat()
        con = bs.db()
        try:
            nw = {r["date"]: r["total"] for r in bs.net_worth(con, [yday, today.isoformat(), later])}
            n = con.execute("SELECT count(*) FROM holdings WHERE source = 'Finnes'").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(nw, {yday: 500, today.isoformat(): 0, later: 0})
        self.assertEqual(n, 0)


class HttpBase(Base):
    """Tjenesten på en ekte port, slik en agent når den."""

    def setUp(self):
        super().setUp()
        import threading
        from http.server import ThreadingHTTPServer
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.bs.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, path, data=None, form=None):
        import json
        import urllib.parse
        import urllib.request
        body = urllib.parse.urlencode(form).encode() if form is not None else data
        req = urllib.request.Request(self.url + path, data=body,
                                     headers={"Sec-Fetch-Site": "same-origin", "Accept": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.load(r)


class Sider(HttpBase):
    """Sidene eieren ser, rendret av tjenesten selv."""

    def html(self, path):
        import urllib.request
        with urllib.request.urlopen(self.url + path) as r:
            self.assertEqual(r.status, 200)
            return r.read().decode()

    def test_kan_legges_pa_hjemskjermen(self):
        import json
        import urllib.request
        self.assertIn("rel=manifest", self.html("/"))
        man = json.loads(self.html("/manifest.webmanifest"))
        self.assertEqual(man["display"], "standalone")
        for icon in man["icons"]:
            with urllib.request.urlopen(self.url + icon["src"]) as r:
                self.assertEqual(r.headers["Content-Type"], "image/png")
                self.assertEqual(r.read(8), b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.url + "/icon-9999.png")

    def test_grafen_kan_dras_i(self):
        import html
        import json
        import re
        import views
        svg = views.chart([1, 2], "x")
        self.assertTrue(svg.startswith("<svg"))  # uten tekster: bare bildet
        out = views.chart([100, None, 300, 200], "x", ["a", "b", "c", "d"])
        pts = json.loads(html.unescape(re.search(r"data-pts='([^']*)'", out).group(1)))
        self.assertEqual([p[2] for p in pts], ["a", "c", "d"])  # hullet følger ikke med
        self.assertEqual([p[0] for p in pts], [0, 50, 100])
        self.assertLess(pts[1][1], pts[2][1])  # høyest verdi øverst
        self.assertIn("<output></output>", out)
        # Teksten som står der når ingen drar, vises også uten skriptet.
        self.assertIn("<output>+5 kr siden sist</output>", views.chart([1, 2], "x", ["a", "b"], "+5 kr siden sist"))
        self.assertIn("src=/app.js", self.html("/"))
        self.assertIn(".scrub", self.html("/app.js"))

    def test_tom_tjeneste_viser_alle_sidene(self):
        bs = self.bs
        self.assertIn("Ingen mål er lagt inn", self.html("/"))
        self.assertIn("Ingen mål er lagt inn", self.html("/mal"))
        self.assertIn("Formue", self.html("/formue"))
        # Måneden som vises først, er forrige hele: den inneværende mangler lønn.
        today = bs.dt.datetime.now(bs.TZ).date()
        last = bs.add_months(today.replace(day=1), -1)
        for path in ("/maned", "/maned?m=tull"):
            self.assertIn(f"Til overs i {bs.views.month_name(last.strftime('%Y-%m'))}", self.html(path))
        self.assertIn("Til overs så langt i", self.html("/maned?m=" + today.strftime("%Y-%m")))
        # Ingen faner: oversikten lenker til sidene, og de lenker tilbake.
        self.assertNotIn("<nav", self.html("/"))
        self.assertIn("<a class=back href=/>", self.html("/formue"))
        self.assertIn("Oppsett og data", self.html("/oppsett"))

    def test_forsiden_viser_storste_mal_og_formuen_grupperer(self):
        bs = self.bs
        today = bs.dt.datetime.now(bs.TZ).date()
        with bs.tx() as con:
            for months, value in ((6, 100000), (0, 160000)):
                con.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?)",
                            (bs.add_months(today, -months).isoformat(), "Megler", "ASK", value, "NOK", "", "x"))
            con.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?)",
                        (today.isoformat(), "Bank", "Boliglån", -500000, "NOK", "", "x"))
        self.call("/goal", form={"name": "Investert", "target": "1000000", "match": "^Megler"})
        self.call("/goal", form={"name": "Buffer", "target": "50000", "match": "^Ingen"})
        home = self.html("/")
        self.assertIn("160\u00a0000 kr", home)
        self.assertIn("16\u00a0% av 1\u00a0000\u00a0000 kr", home)
        self.assertIn("<a href='/mal'><span>Buffer</span>", home)
        self.assertIn("<a href='/formue'><span>Formue</span><b>−340\u00a0000 kr</b>", home)
        self.assertIn("Andre mål", self.html("/mal"))
        wealth = self.html("/formue")
        self.assertIn("−340\u00a0000 kr", wealth)
        # Lånet ble lagt inn i dag: det er ikke en endring i formuen.
        self.assertIn("+60\u00a0000 kr siden", wealth)
        self.assertIn("uten det som er lagt inn etterpå", wealth)
        change = self.call("/api/networth")[-1]["change"]
        self.assertEqual((change["amount"], change["new"]), (60000, ["Bank: Boliglån"]))
        self.assertIn("<span>Lån</span>", wealth)
        self.assertIn("<span>Investeringer</span>", wealth)


    def test_demoen_fyller_en_tom_database_og_sidene_viser_den(self):
        import demo
        demo.bs = self.bs
        demo.seed()
        self.assertIn("1 mill. investert", self.html("/"))
        self.assertIn("<span>Pensjon</span>", self.html("/formue"))
        last = self.bs.add_months(self.bs.dt.datetime.now(self.bs.TZ).date().replace(day=1), -1)
        month = self.html("/maned?m=" + last.strftime("%Y-%m"))
        self.assertIn("Dagligvarer", month)
        self.assertIn("Verksted dekkskift<br>", month)  # avviket vises med rent navn, ikke bankens tekst
        with self.assertRaises(SystemExit):
            demo.seed()


class Hovedbok(HttpBase):
    """Investeringshovedboka gjennom HTTP, slik en agent bruker den."""

    def test_fore_importere_verdsette_og_annullere(self):
        import urllib.error
        r = self.call("/ledger/event", form={"date": "2025-01-02", "account": "Megler ASK", "type": "buy",
                                             "isin": "NO0000000001", "name": "Aksje A", "units": "10",
                                             "amount": "-1 000,00", "fee": "29"})
        self.assertTrue(r["ok"])
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.call("/ledger/event", form={"date": "2025-01-02", "account": "Megler ASK", "type": "SELL",
                                             "isin": "NO0000000001"})
        self.assertEqual(cm.exception.code, 400)
        # Symbolet settes én gang per papir.
        self.call("/ledger/instrument", form={"key": "NO0000000001", "symbol": "AAA.OL"})
        # Import: først bare vis, så lagre, så samme fil igjen (idempotent).
        csv = ("Id\tBokføringsdag\tHandelsdag\tPortefølje\tTransaksjonstype\tVerdipapir\tISIN\t"
               "Antall\tKurs\tTotale Avgifter\tBeløp\n"
               "1\t2025-02-01\t2025-02-01\t1\tINNSKUDD\t\t\t\t\t\t500\n").encode("utf-8")
        dry = self.call("/ledger/import?format=nordnet-csv&account=Megler%20ASK&dry_run=1", data=csv)
        self.assertEqual(len(dry["events"]), 1)
        self.assertEqual(self.count("SELECT count(*) FROM ledger"), 1)
        r = self.call("/ledger/import?format=nordnet-csv&account=Megler%20ASK", data=csv)
        self.assertEqual((r["new"], r["duplicates"]), (1, 0))
        r = self.call("/ledger/import?format=nordnet-csv&account=Megler%20ASK", data=csv)
        self.assertEqual((r["new"], r["duplicates"]), (0, 1))
        # Verdsetting: kursen hentes for symbolet og hovedboka blir en rad i holdings.
        self.bs.fetch_price = lambda sym: (120.0, "2026-12-01", "NOK")
        self.bs.search_symbol = lambda isin: self.fail("symbolet er satt, ingen søk")
        self.bs.value_all()
        p = self.call("/api/portfolio")
        self.assertEqual(p["holdings"][0]["value"], 1200)
        self.assertEqual(p["accounts"][0]["cash"], -500)
        hold = self.call("/api/holdings")
        self.assertEqual([(h["source"], h["kind"], h["value"]) for h in hold],
                         [("Megler ASK", "verdipapirer", 1200)])
        # Annullering: hendelsen står, men telles ikke.
        first = self.call("/api/ledger")[0]["id"]
        self.call("/ledger/void", form={"id": str(first)})
        self.assertEqual(len(self.call("/api/ledger")), 1)
        self.assertEqual(len(self.call("/api/ledger?include_void=1")), 2)
        # Et fond uten symbol slås opp på ISIN én gang, og funnet lagres.
        self.call("/ledger/event", form={"date": "2025-03-01", "account": "Megler ASK", "type": "BUY",
                                         "isin": "SE0000000001", "name": "Fond", "units": "1", "amount": "-100"})
        self.bs.search_symbol = lambda isin: "0P0000TEST.IR"
        self.bs.value_all()
        self.bs.search_symbol = lambda isin: self.fail("søket skal ikke gjentas")
        self.bs.value_all()
        inst = {i["key"]: i["symbol"] for i in self.call("/api/instruments")}
        self.assertEqual(inst["SE0000000001"], "0P0000TEST.IR")
        actions = [e["action"] for e in self.call("/api/events") if e["actor"] != "auto"]
        self.assertEqual(actions, ["ledger/event", "ledger/instrument", "ledger/import", "ledger/import",
                                   "ledger/void", "ledger/event"])


class Historikk(Base):
    def test_formuen_fylles_bakover_med_historiske_kurser(self):
        con = self.bs.db()
        self.bs.insert_events(con, [
            {"date": "2026-08-15", "account": "Megler ASK", "type": "BUY", "isin": "NO0000000001",
             "symbol": "AAA.OL", "units": 10, "amount": -1000, "source": "t", "ext_id": "1"},
            {"date": "2026-10-10", "account": "Megler ASK", "type": "BUY", "isin": "NO0000000001",
             "symbol": "AAA.OL", "units": 10, "amount": -1200, "source": "t", "ext_id": "2"}], "test")
        # En verdi lagt inn for hånd går foran den utregnede.
        con.execute("INSERT INTO holdings VALUES ('2026-09-30', 'Megler ASK', 'verdipapirer', 1, 'NOK', 'hånd', 'x')")
        con.commit()
        self.bs.fetch_history = lambda sym, years=10: (
            [("2026-08-01", 100.0), ("2026-09-01", 110.0), ("2026-10-01", 120.0), ("2026-11-01", 130.0)], "NOK")
        errors = []
        self.bs.backfill_history(con, errors)
        con.commit()
        rows = {r["date"]: r["value"] for r in con.execute(
            "SELECT date, value FROM holdings WHERE source = 'Megler ASK' ORDER BY date")}
        con.close()
        self.assertEqual(errors, [])
        self.assertEqual(rows["2026-08-31"], 1000)   # 10 × 100
        self.assertEqual(rows["2026-09-30"], 1)      # håndført rad står
        self.assertEqual(rows["2026-10-31"], 2400)   # 20 × 120
        self.assertEqual(rows["2026-11-30"], 2600)   # 20 × 130
        # Historikken hentes ikke på nytt.
        self.bs.fetch_history = lambda *a, **k: self.fail("hentet på nytt")
        con = self.bs.db()
        self.bs.backfill_history(con, errors)
        con.close()


class Mcp(HttpBase):
    """Tally som MCP-server, slik Claude Code snakker med den."""

    def rpc(self, method, params=None, id_=1, headers=None):
        import json
        import urllib.request
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if id_ is not None:
            msg["id"] = id_
        req = urllib.request.Request(self.url + "/mcp", data=json.dumps(msg).encode(), headers={
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            **(headers or {})})
        with urllib.request.urlopen(req) as r:
            return r.status, (json.loads(r.read() or b"null"))

    def tool(self, tool_name, **args):
        import json
        _, r = self.rpc("tools/call", {"name": tool_name, "arguments": args})
        res = r["result"]
        return res["isError"], (json.loads(res["content"][0]["text"]) if not res["isError"]
                                else res["content"][0]["text"])

    def test_handtrykk_verktoy_og_endringer(self):
        import urllib.error
        _, r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "test", "version": "0"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("Ingen personlige investeringsråd", r["result"]["instructions"])
        status, body = self.rpc("notifications/initialized", id_=None)
        self.assertEqual((status, body), (202, None))
        _, r = self.rpc("tools/list")
        tools = {t["name"]: t for t in r["result"]["tools"]}
        self.assertIn("portfolio", tools)
        self.assertTrue(tools["portfolio"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["add_ledger_event"]["annotations"]["readOnlyHint"])
        err, out = self.tool("add_ledger_event", date="2025-01-02", account="Megler ASK", type="BUY",
                             isin="NO0000000001", symbol="AAA.OL", units=10, amount=-1000)
        self.assertFalse(err)
        err, out = self.tool("add_ledger_event", date="2025-01-02", account="Megler ASK", type="SELL")
        self.assertTrue(err)
        self.bs.fetch_price = lambda sym: (150.0, "2026-12-01", "NOK")
        self.bs.value_all()
        err, p = self.tool("portfolio")
        self.assertEqual(p["total"]["value"], 1500)
        err, _ = self.tool("set_goal", name="Investert", target=1000000, match="verdipapirer")
        err, g = self.tool("goals")
        self.assertEqual(g[0]["current"], 1500)
        err, out = self.tool("import_statement", format="nordnet-csv", dry_run=True,
                             content="Id;Bokføringsdag;Transaksjonstype;Beløp\n1;2025-02-01;INNSKUDD;500\n")
        self.assertEqual(len(out["events"]), 1)
        err, ch = self.tool("changes")
        self.assertTrue(all(c["actor"].endswith("via mcp") for c in ch if c["actor"] != "auto"))
        _, r = self.rpc("nope/nope")
        self.assertEqual(r["error"]["code"], -32601)
        # En side på nettet kan ikke bruke eierens nettleser mot MCP-en.
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.rpc("tools/list", headers={"Origin": "https://ond.example"})
        self.assertEqual(cm.exception.code, 403)


FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys, time
q = sys.stdin.read()
def say(**msg):
    print(json.dumps(msg), flush=True)
def event(kind, **rest):
    say(type="stream_event", event=dict(type=kind, **rest))
if "TREG" in q:
    time.sleep(5)
if "FEIL" in q:
    say(type="result", is_error=True, result="Not logged in")
    sys.exit(1)
# Slik Claude Code 2.1 skriver strømmen: innledning, verktøykall, tenking, svar.
say(type="system", subtype="init")
print("ikke json")
event("message_start")
event("content_block_delta", index=0, delta={"type": "text_delta", "text": "La meg se."})
event("content_block_start", index=1, content_block={"type": "tool_use", "name": "mcp__tally__goals"})
say(type="user", message={"content": [{"type": "tool_result"}]})
event("message_start")
event("content_block_start", index=0, content_block={"type": "thinking", "thinking": ""})
event("content_block_delta", index=0, delta={"type": "thinking_delta", "thinking": "hemmelig"})
event("content_block_delta", index=1, delta={"type": "text_delta", "text": "Du er "})
event("content_block_delta", index=1, delta={"type": "text_delta", "text": "halvveis."})
say(type="result", subtype="success", is_error=False, result=json.dumps(
    {"stdin": q, "argv": sys.argv[1:], "env": sorted(os.environ), "cwd": os.getcwd()}))
"""


class Spor(HttpBase):
    """«Spør»: et spørsmål på siden, svar fra Claude med bare leseverktøy."""

    def setUp(self):
        super().setUp()
        for k in self.bs.ASK_ENV:
            os.environ.pop(k, None)

    def tearDown(self):
        for k in self.bs.ASK_ENV + ("ASK_HOME", "UVEDKOMMENDE"):
            os.environ.pop(k, None)
        super().tearDown()

    def page(self, path="/spor", form=None):
        import urllib.error
        import urllib.parse
        import urllib.request
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers={"Sec-Fetch-Site": "same-origin"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode()

    def rpc(self, path, method, params=None):
        import json
        import urllib.request
        req = urllib.request.Request(
            self.url + path, headers={"Content-Type": "application/json"},
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode())
        with urllib.request.urlopen(req) as r:
            return json.load(r)

    def test_av_uten_innlogging(self):
        self.assertFalse(self.bs.ask_enabled())
        self.assertNotIn("/spor", self.page("/")[1])
        self.assertIn("ikke satt opp", self.page()[1])
        status, body = self.page(form={"q": "Hva brukte jeg?"})
        self.assertEqual(status, 400)
        self.assertEqual(self.count("SELECT count(*) FROM asks"), 0)

    def test_sporsmal_venter_og_far_svar(self):
        import threading
        import time
        bs = self.bs
        go, started, seen = threading.Event(), threading.Event(), []

        def fake(question, progress):
            seen.append(question)
            progress("", "mcp__tally__month_summary")
            started.wait(5)
            progress("Du brukte **mest**", "")
            go.wait(5)
            if "feil" in question:
                raise bs.AskFailed("Claude svarte ikke: utløpt innlogging")
            return "Du brukte **mest** på mat.\n\n- Mat: 5 000 kr\n- <script>x</script>"
        bs.ask_enabled, bs.run_claude = (lambda: True), fake

        home = self.page("/")[1]
        self.assertIn("action=/spor", home)
        self.assertIn("<button>Spør</button>", home)
        self.assertIn("class=chips", self.page()[1])
        self.assertIn(">Hva med mat?</textarea>", self.page("/spor?q=Hva%20med%20mat%3F")[1])

        status, body = self.page(form={"q": "  Hva brukte <b>jeg</b>?  "})
        self.assertEqual(status, 200)  # 303 til /spor, som viser at svaret ventes
        self.assertIn("Leser månedssammendraget …", body)
        self.assertIn("<noscript><meta http-equiv=refresh", body)
        self.assertIn("<section id=svar data-wait>", body)
        self.assertIn("Hva brukte &lt;b&gt;jeg&lt;/b&gt;?", body)
        # Skriptet henter svaret mens det skrives.
        self.assertIn("/spor/svar", self.page("/app.js")[1])
        started.set()
        for _ in range(50):
            now = self.call("/spor/svar")
            if "Claude skriver" in now["html"]:
                break
            time.sleep(.05)
        self.assertTrue(now["waiting"])
        self.assertIn("<p>Du brukte <b>mest</b></p><p class=wait>Claude skriver …</p>", now["html"])
        # Mens Claude tenker, sier siden det, uten å vise tankene.
        import views
        self.assertEqual(views.answer_body({"status": "venter"}, {"text": "", "tool": "tenker"}),
                         "<p class=wait>Claude tenker …</p>")
        # Ett spørsmål om gangen, og tomme og for lange avvises.
        self.assertEqual(self.page(form={"q": "Et til"})[0], 400)
        go.set()
        bs.ask_thread.join(5)
        self.assertEqual(self.page(form={"q": " "})[0], 400)
        self.assertEqual(self.page(form={"q": "x" * (bs.ASK_MAX + 1)})[0], 400)
        self.assertEqual(seen, ["Hva brukte <b>jeg</b>?"])

        body = self.page()[1]
        self.assertNotIn("http-equiv=refresh", body)
        self.assertNotIn("data-wait", body)
        self.assertEqual(bs.ask_live, {})
        self.assertFalse(self.call("/spor/svar")["waiting"])
        self.assertIn("<p>Du brukte <b>mest</b> på mat.</p>", body)
        self.assertIn("<li>Mat: 5 000 kr</li><li>&lt;script&gt;x&lt;/script&gt;</li>", body)

        self.page(form={"q": "Dette går feil"})
        bs.ask_thread.join(5)
        body = self.page()[1]
        self.assertIn("<p class=neg>Claude svarte ikke: utløpt innlogging</p>", body)
        self.assertIn("Tidligere", body)  # det første spørsmålet står under
        self.assertEqual(self.count("SELECT count(*) FROM asks WHERE status='venter'"), 0)

    def test_bare_de_siste_beholdes_og_omstart_rydder(self):
        bs = self.bs
        bs.ask_enabled, bs.run_claude = (lambda: True), (lambda q, progress: "svar")
        bs.ASK_KEEP = 3
        for i in range(5):
            bs.ask_start(f"spørsmål {i}", "test")
            bs.ask_thread.join(5)
        self.assertEqual(self.count("SELECT count(*) FROM asks"), 3)
        with bs.tx() as con:
            con.execute("INSERT INTO asks (at, who, question, status) VALUES ('2026-01-01T00:00:00+00:00','x','y','venter')")
        bs.ask_recover()
        self.assertEqual(self.count("SELECT count(*) FROM asks WHERE status='venter'"), 0)
        self.assertIn("Avbrutt", self.page()[1])

    def test_claude_far_bare_leseverktoy(self):
        import json
        bs = self.bs
        bs.PORT = self.srv.server_port
        argv = bs.ask_argv()
        write = [t[0] for t in bs.MCP_TOOLS if not t[5]]
        read = [t[0] for t in bs.MCP_TOOLS if t[5]]
        self.assertTrue(write and read)
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertIn("--strict-mcp-config", argv)
        for name in read:
            self.assertIn(f"mcp__tally__{name}", argv)
        self.assertFalse([a for a in argv for w in write if a.endswith("__" + w)])
        url = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["tally"]["url"]
        self.assertTrue(url.endswith("/mcp/les"))
        # Og veien den får, har selv bare leseverktøyene, uansett hva som blir bedt om.
        names = [t["name"] for t in self.rpc("/mcp/les", "tools/list")["result"]["tools"]]
        self.assertEqual(sorted(names), sorted(read))
        self.assertEqual(len(self.rpc("/mcp", "tools/list")["result"]["tools"]), len(bs.MCP_TOOLS))
        r = self.rpc("/mcp/les", "tools/call", {"name": "set_fact", "arguments": {"key": "a", "value": "b"}})
        self.assertEqual(r["error"]["code"], -32602)
        self.assertEqual(self.count("SELECT count(*) FROM facts"), 0)
        r = self.rpc("/mcp/les", "tools/call", {"name": "goals", "arguments": {}})
        self.assertFalse(r["result"]["isError"])
        # Svarene der er små: Claude har ingen filverktøy å lese et for stort svar med.
        call = {"name": "status", "arguments": {}}
        self.assertNotIn("structuredContent", self.rpc("/mcp/les", "tools/call", call)["result"])
        self.assertIn("structuredContent", self.rpc("/mcp", "tools/call", call)["result"])
        self.assertEqual(bs.ask_env("/x")["MAX_MCP_OUTPUT_TOKENS"], "100000")
        big = {"categories": {"Mat": {"sum": -5.0, "transactions": [["konto", "id1"], ["konto", "id2"]]}},
               "recurring": [{"merchant": "x", "transactions": [["konto", "id3"]]}],
               "transactions": [{"id": "id1", "amount": -5.0}], "tom": {"transactions": []}}
        self.assertEqual(bs.slim(big), {"categories": {"Mat": {"sum": -5.0}}, "recurring": [{"merchant": "x"}],
                                        "transactions": [{"id": "id1", "amount": -5.0}], "tom": {"transactions": []}})

    def test_ekte_prosess_med_rent_miljo(self):
        import json
        bs = self.bs
        fake = os.path.join(self.dir.name, "claude")
        with open(fake, "w") as f:
            f.write(FAKE_CLAUDE)
        os.chmod(fake, 0o755)
        bs.ASK_CMD = fake
        os.environ["ASK_HOME"] = os.path.join(self.dir.name, "hjem")
        self.assertFalse(bs.ask_enabled())
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "test-token\n"
        self.assertEqual(bs.ask_env("/x")["CLAUDE_CODE_OAUTH_TOKEN"], "test-token")
        os.environ["UVEDKOMMENDE"] = "skal ikke følge med"
        self.assertTrue(bs.ask_enabled())
        live = []
        out = json.loads(bs.run_claude("--model x\nHva er formuen?", lambda text, tool: live.append((text, tool))))
        # Teksten før et verktøykall er ikke svaret, og tenkingen vises aldri.
        self.assertEqual(live, [("La meg se.", ""), ("La meg se.", "mcp__tally__goals"), ("", "tenker"),
                                ("Du er ", ""), ("Du er halvveis.", "")])
        self.assertNotIn("--effort", out["argv"])
        bs.ASK_EFFORT = "low"
        self.assertEqual(bs.ask_argv()[-2:], ["--effort", "low"])
        bs.ASK_EFFORT = ""
        self.assertIn("stream-json", out["argv"])
        self.assertIn("Spørsmål: --model x\nHva er formuen?", out["stdin"])
        self.assertIn("Dagens dato er ", out["stdin"])
        self.assertNotIn("--model", out["argv"])  # spørsmålet er aldri et flagg
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", out["env"])
        self.assertNotIn("UVEDKOMMENDE", out["env"])
        self.assertNotIn("DATA_DIR", out["env"])
        self.assertEqual(os.path.realpath(out["cwd"]), os.path.realpath(os.environ["ASK_HOME"]))
        with self.assertRaisesRegex(bs.AskFailed, "Not logged in"):
            bs.run_claude("FEIL")
        bs.ASK_TIMEOUT = 0.3
        with self.assertRaisesRegex(bs.AskFailed, "mer enn"):
            bs.run_claude("TREG")
        bs.ASK_CMD = os.path.join(self.dir.name, "finnes-ikke")
        self.assertFalse(bs.ask_enabled())
        with self.assertRaisesRegex(bs.AskFailed, "Fikk ikke startet"):
            bs.run_claude("Hei")


if __name__ == "__main__":
    unittest.main()

"""Tester for investeringshovedboka og importørene. Alle data er oppdiktet.

Lokalt: `python3 server/test_ledger.py`.
"""

import datetime as dt
import os
import sys
import io
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importers  # noqa: E402
import ledger  # noqa: E402

D = dt.date(2026, 12, 1)


def ev(date, type_, **kw):
    e = {"id": kw.pop("id", None), "date": date, "account": kw.pop("account", "Megler ASK"),
         "type": type_, "isin": None, "symbol": None, "name": None, "units": None,
         "price": None, "amount": None, "fee": None, "currency": "NOK"}
    e.update(kw)
    return e


class Xirr(unittest.TestCase):
    def test_som_excel(self):
        # Eksempelet fra Microsofts dokumentasjon av XIRR: 0,373362535.
        flows = [("2008-01-01", -10000), ("2008-03-01", 2750), ("2008-10-30", 4250),
                 ("2009-02-15", 3250), ("2009-04-01", 2750)]
        self.assertAlmostEqual(ledger.xirr(flows), 0.373362535, places=6)

    def test_ett_aar_ti_prosent(self):
        self.assertAlmostEqual(ledger.xirr([("2025-01-01", -1000), ("2026-01-01", 1100)]), 0.10, places=6)

    def test_tap_og_ingen_losning(self):
        self.assertAlmostEqual(ledger.xirr([("2025-01-01", -1000), ("2026-01-01", 500)]), -0.5, places=6)
        self.assertIsNone(ledger.xirr([("2025-01-01", -1000)]))
        self.assertIsNone(ledger.xirr([("2025-01-01", -1000), ("2026-01-01", -5)]))


class Fifo(unittest.TestCase):
    def events(self):
        return [
            ev("2024-01-10", "BUY", id=1, isin="NO0000000001", symbol="AAA.OL", name="Aksje A",
               units=10, amount=-1029, fee=29),
            ev("2024-06-10", "BUY", id=2, isin="NO0000000001", units=10, amount=-2029, fee=29),
            ev("2025-03-01", "SELL", id=3, isin="NO0000000001", units=15, amount=2971, fee=29),
            ev("2025-05-01", "DIVIDEND", id=4, isin="NO0000000001", amount=50),
        ]

    def test_eldste_kjop_selges_forst(self):
        p = ledger.portfolio(self.events(), {"AAA.OL": {"price": 250.0, "date": "2026-11-30"}}, D)
        h = p["holdings"][0]
        # Salget tok hele det første kjøpet (1029) og halve det andre (1014,50).
        self.assertEqual(p["realized"][0]["cost"], 2043.5)
        self.assertEqual(p["realized"][0]["gain"], 927.5)
        self.assertEqual(h["units"], 5)
        self.assertEqual(h["cost"], 1014.5)
        self.assertEqual(h["value"], 1250)
        self.assertEqual(h["unrealized"], 235.5)
        self.assertEqual(h["dividends"], 50)
        self.assertEqual(h["total_gain"], 235.5 + 927.5 + 50)
        self.assertGreater(h["xirr"], 0)
        self.assertEqual(p["warnings"], [])

    def test_gevinst_per_aar(self):
        g = ledger.gains_by_year(self.events())
        self.assertEqual([b["year"] for b in g], ["2025"])
        self.assertEqual(g[0]["net"], 927.5)
        self.assertEqual(g[0]["dividends"], 50)

    def test_salg_over_beholdning_er_feil(self):
        e = self.events() + [ev("2025-06-01", "SELL", id=5, isin="NO0000000001", units=50, amount=100)]
        p = ledger.portfolio(e, {}, D)
        self.assertTrue(any(w["level"] == "feil" and 5 in w["events"] for w in p["warnings"]))


class Tilbakebetaling(unittest.TestCase):
    def test_senker_kostpris_og_overskudd_er_gevinst(self):
        e = [ev("2025-01-01", "BUY", isin="SE0000000001", name="Fond", units=100, amount=-1000),
             ev("2025-06-01", "RETURN_OF_CAPITAL", isin="SE0000000001", units=100, amount=400)]
        h = ledger.portfolio(e, {}, D)["holdings"][0]
        self.assertEqual(h["cost"], 600)
        e.append(ev("2025-07-01", "RETURN_OF_CAPITAL", isin="SE0000000001", units=100, amount=700))
        p = ledger.portfolio(e, {}, D)
        self.assertEqual(p["holdings"][0]["cost"], 0)
        self.assertEqual(p["realized"][0]["gain"], 100)


class Splitt(unittest.TestCase):
    def test_splitt_endrer_antall_ikke_kostpris(self):
        e = [ev("2025-01-01", "BUY", symbol="BBB.OL", units=10, amount=-1000),
             ev("2025-02-01", "SPLIT", symbol="BBB.OL", units=30)]
        h = ledger.portfolio(e, {"BBB.OL": {"price": 30.0, "date": "2026-12-01"}}, D)["holdings"][0]
        self.assertEqual(h["units"], 40)
        self.assertEqual(h["cost"], 1000)
        self.assertEqual(h["value"], 1200)


class Konto(unittest.TestCase):
    def test_innskudd_gir_kontoavkastning_og_gebyrer_telles(self):
        e = [ev("2025-12-01", "CASH_IN", amount=1000),
             ev("2025-12-02", "BUY", symbol="CCC.OL", units=10, amount=-1000),
             ev("2026-03-31", "FEE", amount=-10),
             ev("2026-06-01", "CASH_IN", amount=10)]
        p = ledger.portfolio(e, {"CCC.OL": {"price": 110.0, "date": "2026-12-01"}}, D)
        a = p["accounts"][0]
        self.assertEqual(a["cash"], 0)
        self.assertEqual(a["fees"], -10)
        self.assertEqual(a["value"], 1100)
        self.assertAlmostEqual(a["xirr_account"], 0.09, delta=0.01)
        self.assertIsNotNone(a["xirr_securities"])

    def test_mangler_kurs_og_symbol_varsles(self):
        e = [ev("2025-01-01", "BUY", isin="NO0000000002", name="Unotert", units=1, amount=-100)]
        p = ledger.portfolio(e, {}, D)
        self.assertEqual(p["total"]["unvalued"], 1)
        self.assertIsNone(p["total"]["xirr"])
        self.assertTrue(any("Yahoo-symbol" in w["message"] for w in p["warnings"]))


# Oppdiktet tekst i formen pdftotext -layout gir for Nordnets eksport.
PDF = """
                                                                        Nr 1000000001
SLUTTSEDDEL I KOMMISJON                                     Utskriftsdato 07.12.2026
Portefølje:            12345678
Kontohaver:            Ola Nordmann
Person-/Organisasjonsnr: 01010112345
Handelsdag:            02.03.2026
Oppgjørsdag:           04.03.2026

På vegne av deg har vi kjøpt følgende verdipapir:
AAA (ISIN NO0000000001) - Aksje A ASA
   Antall          Pris        Valuta    Marked             Tid
   10              101,5000    NOK       OSLO EXCHANGE      09:01:02.123
   5               102,0000    NOK       OSLO EXCHANGE      09:01:03.456
   15              101,6667

Avregning
Beløp (NOK)                1 525,00
Kurtasje (NOK)                29,00
Avgift (NOK)                   0,00
Rente (NOK)                    0,00
Å betale (NOK)             1 554,00
\f
INNSKUDD                                                    Utskriftsdato 07.12.2026
Portefølje:            12345678
Kontohaver:            Ola Nordmann
Handelsdag:            01.03.2026
Valutadag:             01.03.2026
Bokføringsdag:         01.03.2026
Transaksjonstekst:     Innskudd KID fra 00000000000
Verifikationsnummer:   555001
Beløp:                 2 000,00 NOK
\f
PLATTFORMAVGIFT                                             Utskriftsdato 07.12.2026
Portefølje:            12345678
Bokføringsdag:         01.04.2026
Transaksjonstekst:     Plattformavgift forrige kvartal
Verifikationsnummer:   555002
Beløp:                 -12,34 NOK
\f
TILBAKEBETALING                                             Utskriftsdato 07.12.2026
Portefølje:            12345678
Bokføringsdag:         15.05.2026
Verdipapir:            Fond B
ISIN:                  SE0000000001
Antall:                3.123456
Transaksjonstekst:     Kapitalutbetaling - tilbakebetaling av innbetalt kapital
Verifikationsnummer:   555003
Beløp:                 45,60 NOK
"""

CSV = ("Id\tBokføringsdag\tHandelsdag\tOppgjørsdag\tPortefølje\tTransaksjonstype\tVerdipapir\tISIN\t"
       "Antall\tKurs\tRente\tTotale Avgifter\tValuta\tBeløp\tValuta\tKjøpsverdi\tValuta\tResultat\t"
       "Valuta\tTotalt antall\tSaldo\tVekslingskurs\tTransaksjonstekst\tMakuleringsdato\t"
       "Sluttseddelnummer\tVerifikationsnummer\tKurtasje\tValuta\n"
       "9001\t2026-03-04\t2026-03-02\t2026-03-04\t12345678\tKJØPT\tAksje A\tNO0000000001\t15\t101,6667\t\t29\tNOK\t"
       "-1 554\tNOK\t\t\t\t\t15\t446\t\t\t\t1000000001\t1\t29\tNOK\n"
       "9002\t2026-03-01\t2026-03-01\t2026-03-01\t12345678\tINNSKUDD\t\t\t\t\t\t\t\t2 000\tNOK\t\t\t\t\t\t2000\t\t"
       "Innskudd\t\t\t2\t\t\n"
       "9003\t2026-04-01\t2026-04-01\t2026-04-01\t12345678\tKJØPT\tFeil\tNO0000000009\t1\t1\t\t\tNOK\t-1\tNOK\t\t\t\t\t"
       "\t\t\t\t2026-04-02\t\t3\t\t\n"
       "9004\t2026-05-01\t2026-05-01\t2026-05-01\t12345678\tUKJENT TYPE\t\t\t\t\t\t\t\t1\tNOK\n")


class Nordnet(unittest.TestCase):
    def test_pdf_tekst(self):
        events, warnings = importers.nordnet_pdf(PDF)
        self.assertEqual(warnings, [])
        self.assertEqual([e["type"] for e in events], ["BUY", "CASH_IN", "FEE", "RETURN_OF_CAPITAL"])
        buy, cash, fee, roc = events
        self.assertEqual(buy["date"], "2026-03-02")
        self.assertEqual(buy["units"], 15)
        self.assertEqual(buy["amount"], -1554)
        self.assertEqual(buy["fee"], 29)
        self.assertEqual(buy["isin"], "NO0000000001")
        self.assertEqual(buy["symbol"], "AAA.OL")
        self.assertEqual(buy["ext_id"], "1000000001")
        self.assertEqual(buy["account"], "Nordnet 12345678")
        self.assertEqual((cash["amount"], cash["ext_id"]), (2000, "555001"))
        self.assertEqual(fee["amount"], -12.34)
        self.assertEqual((roc["isin"], roc["units"], roc["amount"]), ("SE0000000001", 3.123456, 45.6))
        # Navn og personnummer følger aldri med.
        self.assertNotIn("Nordmann", repr(events))
        self.assertNotIn("01010112345", repr(events))

    def test_pdf_kan_leses_inn_i_hovedboka(self):
        events, _ = importers.nordnet_pdf(PDF, account="Nordnet ASK")
        p = ledger.portfolio(events, {"AAA.OL": {"price": 110.0, "date": "2026-12-01"}}, D)
        a = p["accounts"][0]
        self.assertEqual(a["account"], "Nordnet ASK")
        self.assertAlmostEqual(a["cash"], 2000 - 1554 - 12.34 + 45.6, places=2)

    def test_csv(self):
        events, warnings = importers.nordnet_csv(("﻿" + CSV).encode("utf-16-le"))
        self.assertEqual([e["type"] for e in events], ["BUY", "CASH_IN"])  # makulert og ukjent hoppes over
        self.assertEqual(events[0]["amount"], -1554)
        self.assertEqual(events[0]["units"], 15)
        self.assertEqual(events[0]["date"], "2026-03-02")
        self.assertTrue(any("UKJENT TYPE" in w for w in warnings))

    def test_tally_pwa_sikkerhetskopi(self):
        import json
        state = {"version": 2, "accounts": [{"id": "a1", "name": "Min ASK", "type": "ASK"}],
                 "instruments": [{"isin": "NO0000000001", "ticker": "AAA", "name": "Aksje A"},
                                 {"isin": "NO0000000002", "ticker": "0P0000TEST.IR", "name": "Fond"}],
                 "events": [
                     {"id": "e1", "accountId": "a1", "date": "2025-01-02", "type": "TRADE_BUY",
                      "isin": "NO0000000001", "quantity": 10, "pricePerShare": 100, "fee": 29,
                      "amount": 1000, "source": "MANUAL"},
                     {"id": "e2", "accountId": "a1", "date": "2025-02-02", "type": "TRADE_SELL",
                      "isin": "NO0000000001", "quantity": 5, "pricePerShare": 120, "fee": 29,
                      "amount": 600, "source": "MANUAL"},
                     {"id": "e3", "accountId": "a1", "date": "2025-03-02", "type": "DIVIDEND",
                      "isin": "NO0000000001", "quantity": 5, "perShare": 2, "amount": 10, "source": "AUTO"},
                     {"id": "e4", "accountId": "a1", "date": "2025-01-01", "type": "TRADE_BUY",
                      "isin": "NO0000000002", "quantity": 1, "pricePerShare": 50, "amount": 50,
                      "source": "MANUAL"}]}
        events, warnings = importers.tally_json(json.dumps(state))
        self.assertEqual(warnings, [])
        by = {e["ext_id"]: e for e in events}
        self.assertEqual(by["e1"]["amount"], -1029)
        self.assertEqual(by["e2"]["amount"], 571)
        self.assertEqual(by["e1"]["symbol"], "AAA.OL")
        self.assertEqual(by["e4"]["symbol"], "0P0000TEST.IR")
        self.assertEqual(by["e1"]["account"], "Min ASK")
        p = ledger.portfolio(events, {}, D)
        self.assertEqual(p["realized"][0]["gain"], 571 - 514.5)

    def test_vps_xlsx(self):
        import base64, zipfile
        rows = [["Account", "ISIN", "Trade date", "Volume", "Fees", "Amount", "Price",
                 "Currency code", "Security", "VPS serial number"],
                ["X", "NO0000000001", 45658.0, 10.0, 25.0, -1000.0, 100.0, "NOK", "Aksje A", 111.0],
                ["X", "NO0000000001", "01.02.2025", -4.0, 25.0, 480.0, 120.0, "NOK", "Aksje A", 112.0],
                ["X", "NO0000000002", 45700.0, 3.0, 0.0, 0.0, 0.0, "NOK", "Fond B", 113.0]]
        strings, idx = [], {}

        def cell(r, c, v):
            ref = chr(65 + c) + str(r)
            if isinstance(v, float):
                return f'<c r="{ref}"><v>{v}</v></c>'
            if v not in idx:
                idx[v] = len(strings)
                strings.append(v)
            return f'<c r="{ref}" t="s"><v>{idx[v]}</v></c>'
        sheet = "".join(f'<row r="{r}">' + "".join(cell(r, c, v) for c, v in enumerate(row)) + "</row>"
                        for r, row in enumerate(rows, start=1))
        m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("xl/workbook.xml", f'<workbook {m} xmlns:r="http://schemas.openxmlformats.org/'
                       'officeDocument/2006/relationships"><sheets><sheet name="Transactions" '
                       'sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxml'
                       'formats.org/package/2006/relationships"><Relationship Id="rId1" '
                       'Target="worksheets/sheet1.xml"/></Relationships>')
            z.writestr("xl/sharedStrings.xml", f"<sst {m}>" + "".join(
                f"<si><t>{t}</t></si>" for t in strings) + "</sst>")
            z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {m}><sheetData>{sheet}</sheetData></worksheet>")
        for data in (buf.getvalue(), base64.b64encode(buf.getvalue()).decode()):
            events, warnings = importers.vps_xlsx(data, "VPS-konto")
            self.assertEqual([e["type"] for e in events], ["BUY", "SELL", "TRANSFER_IN"])
            self.assertEqual(events[0]["date"], "2025-01-01")
            self.assertEqual(events[0]["amount"], -1025)
            self.assertEqual(events[1]["date"], "2025-02-01")
            self.assertEqual(events[1]["amount"], 455)
            self.assertEqual(events[0]["ext_id"], "111")
            p = ledger.portfolio(events, {}, D)
            self.assertEqual(p["realized"][0]["gain"], 455 - 410)

    def test_tall(self):
        self.assertEqual(importers.no_number("12 345,67"), 12345.67)
        self.assertEqual(importers.no_number("-99,99 NOK"), -99.99)
        self.assertEqual(importers.no_number("12.345678"), 12.345678)
        self.assertEqual(importers.no_number("1.234,5"), 1234.5)


if __name__ == "__main__":
    unittest.main()

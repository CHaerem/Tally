"""Import av meglernes eksporter til hendelser i hovedboka (ledger.py).

Hver importør tar filinnholdet og gir (hendelser, advarsler). Hver hendelse
har `source` og `ext_id`, så samme fil kan leses inn flere ganger uten
duplikater. Importørene leser bare feltene hovedboka trenger. Navn og
personnummer i eksporten blir aldri med.

  nordnet_pdf   teksten fra `pdftotext -layout` av Nordnets
                transaksjonseksport (PDF med én seksjon per sluttseddel
                eller kontanthendelse). Python har ingen PDF-leser i
                standardbiblioteket, så teksten lages der fila er.
  vps_xlsx      transaksjonseksporten fra VPS Investortjenester (XLSX, lest
                med zipfile, ingen avhengigheter). Ikke prøvd mot eierens fil.
  tally_json    sikkerhetskopien fra den gamle Tally-PWA-en (LedgerState v2).
  nordnet_csv   Nordnets CSV-eksport av transaksjoner og notaer (UTF-16,
                tabulator). Formatet er Nordnets kjente, men IKKE prøvd mot
                eierens egen fil ennå.

Tallformatet hos Nordnet er blandet: beløp har mellomrom som tusenskille og
komma som desimal («12 345,67»), mens antall i sluttsedlene har punktum
(«12.345678»). `no_number` tåler begge.
"""

import csv
import hashlib
import io
import re

ISIN = r"[A-Z]{2}[A-Z0-9]{9}[0-9]"


def no_number(s):
    """Norsk tall til float: «12 345,67», «-99,99 NOK», «12.345678», «1.234,5»."""
    if s is None:
        return None
    s = str(s).replace(" ", " ").replace("−", "-").strip()
    s = re.sub(r"[A-Z]{3}$", "", s).strip()
    s = s.replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def no_date(s):
    """DD.MM.ÅÅÅÅ (eller ÅÅÅÅ-MM-DD) til ÅÅÅÅ-MM-DD."""
    s = (s or "").strip()
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = re.match(r"\d{4}-\d{2}-\d{2}", s)
    return m.group(0) if m else None


# --- Nordnet, PDF-eksporten (via pdftotext) ----------------------------------

# Overskriftene som starter en seksjon. Kjente fra eierens eksport (des. 2026):
# SLUTTSEDDEL I KOMMISJON, INNSKUDD, PLATTFORMAVGIFT og TILBAKEBETALING. De
# andre er Nordnets navn i CSV-en og antas å bli brukt i PDF-en også.
PDF_TYPES = {
    "SLUTTSEDDEL I KOMMISJON": None,  # kjøp eller salg; står i teksten
    "SLUTTSEDDEL": None,
    "INNSKUDD": "CASH_IN",
    "UTTAK": "CASH_OUT",
    "PLATTFORMAVGIFT": "FEE",
    "AVGIFT": "FEE",
    "TILBAKEBETALING": "RETURN_OF_CAPITAL",
    "UTBYTTE": "DIVIDEND",
    "KUPONGSKATT": "TAX",
    "KILDESKATT": "TAX",
    "RENTE": "INTEREST",
    "DEBETRENTE": "INTEREST",
    "KREDITRENTE": "INTEREST",
}
_HEAD = re.compile(r"^\s*(" + "|".join(sorted(map(re.escape, PDF_TYPES), key=len, reverse=True))
                   + r")\b\s*(?:Utskriftsdato.*)?$")


def _field(lines, label):
    """Verdien etter «Etikett:», på samme linje eller den neste."""
    rx = re.compile(r"(?:^|\s{2,}|^\s*)" + re.escape(label) + r"\s*:?\s*(.*)$")
    for i, line in enumerate(lines):
        m = rx.search(line)
        if m:
            v = re.split(r"\s{2,}", m.group(1).strip())[0] if m.group(1).strip() else ""
            if not v:
                for nxt in lines[i + 1:i + 3]:
                    if nxt.strip():
                        v = re.split(r"\s{2,}", nxt.strip())[0]
                        break
            return v
    return None


def _sections(text):
    lines = text.replace("\f", "\n").splitlines()
    out, cur = [], None
    for i, line in enumerate(lines):
        m = _HEAD.match(line)
        near = " ".join(lines[max(0, i - 2):i + 3])
        if m and ("Utskriftsdato" in near or "Portefølje" in " ".join(lines[i:i + 12])):
            cur = {"head": m.group(1), "lines": []}
            # «Nr 1234567890» står over overskriften på sluttsedler.
            for prev in lines[max(0, i - 3):i]:
                n = re.search(r"\bNr\.?\s*(\d{6,})", prev)
                if n:
                    cur["nr"] = n.group(1)
            out.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    return out


def nordnet_pdf(text, account=None):
    events, warnings = [], []
    for s in _sections(text):
        lines = s["lines"]
        body = "\n".join(lines)
        portfolio = _field(lines, "Portefølje")
        acct = account or (f"Nordnet {portfolio}" if portfolio else "Nordnet")
        kind = PDF_TYPES[s["head"]]
        ext = s.get("nr") or _field(lines, "Verifikationsnummer") or _field(lines, "Verifikasjonsnummer")
        if not ext:
            ext = "h:" + hashlib.sha256(body.encode()).hexdigest()[:16]
        if kind is None:
            ev = _nordnet_trade(lines, body, acct, ext, warnings)
            if ev:
                events.append(ev)
            continue
        date = no_date(_field(lines, "Bokføringsdag") or _field(lines, "Handelsdag") or "")
        amount = no_number(_field(lines, "Beløp"))
        if not date or amount is None:
            warnings.append(f"{s['head']}: fant ikke dato eller beløp (bilag {ext})")
            continue
        ev = {"date": date, "account": acct, "type": kind, "amount": amount,
              "currency": "NOK", "source": "nordnet", "ext_id": ext,
              "note": _field(lines, "Transaksjonstekst") or s["head"].capitalize()}
        if kind in ("RETURN_OF_CAPITAL", "DIVIDEND", "TAX"):
            isin = _field(lines, "ISIN")
            ev["isin"] = isin if isin and re.fullmatch(ISIN, isin) else None
            ev["name"] = _field(lines, "Verdipapir")
            ev["units"] = no_number(_field(lines, "Antall"))
        if kind == "FEE" and amount > 0:
            ev["amount"] = -amount
        if kind == "CASH_OUT" and amount > 0:
            ev["amount"] = -amount
        events.append(ev)
    return events, warnings


def _nordnet_trade(lines, body, acct, ext, warnings):
    low = body.lower()
    if "kjøpt" in low:
        typ = "BUY"
    elif "solgt" in low:
        typ = "SELL"
    else:
        warnings.append(f"sluttseddel {ext}: fant verken «kjøpt» eller «solgt»")
        return None
    date = no_date(_field(lines, "Handelsdag") or "")
    inst = re.search(r"^\s*(.+?)\s*\(ISIN\s+(" + ISIN + r")\)\s*-\s*(.+?)\s*$", body, re.M)
    if not date or not inst:
        warnings.append(f"sluttseddel {ext}: fant ikke handelsdag eller papir")
        return None
    ticker, isin, name = inst.group(1).strip(), inst.group(2), inst.group(3).strip()
    # Radene i handelstabellen: antall (punktum), pris (komma), valuta, marked, tid.
    rows = re.findall(r"^\s*(\d+(?:\.\d+)?)\s+(\d[\d ]*(?:,\d+)?)\s+([A-Z]{3})\s+(.+?)\s+\d{2}:\d{2}:\d{2}",
                      body, re.M)
    units = sum(float(r[0]) for r in rows)
    market = rows[0][3].strip() if rows else ""
    price = (sum(float(r[0]) * no_number(r[1]) for r in rows) / units) if units else None
    total = no_number(_field(lines, "Å betale (NOK)") or _field(lines, "Å motta (NOK)")
                      or _field(lines, "Å betale") or _field(lines, "Å motta"))
    fee = sum(x for x in (no_number(_field(lines, "Kurtasje (NOK)")),
                          no_number(_field(lines, "Avgift (NOK)"))) if x)
    if not units or total is None:
        warnings.append(f"sluttseddel {ext}: fant ikke antall eller sluttbeløp")
        return None
    # Et rent børssymbol (ikke et fondsnavn) får .OL når handelen var på Oslo Børs.
    symbol = None
    if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", ticker) and "OSLO" in market.upper():
        symbol = ticker + ".OL"
    return {"date": date, "account": acct, "type": typ, "isin": isin, "symbol": symbol,
            "name": name, "units": round(units, 6), "price": price, "fee": fee,
            "amount": -total if typ == "BUY" else total, "currency": "NOK",
            "source": "nordnet", "ext_id": ext, "note": market}


# --- Nordnet, CSV-eksporten --------------------------------------------------

CSV_TYPES = {
    "KJØPT": "BUY", "KJØP": "BUY", "SALG": "SELL", "SOLGT": "SELL",
    "UTBYTTE": "DIVIDEND", "TILBAKEBETALING": "RETURN_OF_CAPITAL",
    "INNSKUDD": "CASH_IN", "INNSKUDD INTERNT": "CASH_IN", "OVERFØRING VIA TRUSTLY": "CASH_IN",
    "UTTAK": "CASH_OUT", "UTTAK INTERNET": "CASH_OUT", "UTTAK INTERNT": "CASH_OUT",
    "PLATTFORMAVGIFT": "FEE", "AVGIFT": "FEE", "DEPOTAVGIFT": "FEE",
    "KUPONGSKATT": "TAX", "UTL. KUPSKATT": "TAX", "UTL KUPSKATT": "TAX", "KILDESKATT": "TAX",
    "DEBETRENTE": "INTEREST", "KREDITRENTE": "INTEREST", "RENTE": "INTEREST",
    "INNLEGG VP": "TRANSFER_IN", "BYTTE INNLEGG VP": "TRANSFER_IN",
    "UTTAK VP": "TRANSFER_OUT", "BYTTE UTTAK VP": "TRANSFER_OUT",
}


def _decode(data):
    if isinstance(data, str):
        return data
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def nordnet_csv(data, account=None):
    text = _decode(data)
    first = text.splitlines()[0] if text else ""
    delim = "\t" if "\t" in first else ";"
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], ["tom fil"]
    head = [h.strip() for h in rows[0]]

    def col(name, *alts):
        for n in (name, *alts):
            if n in head:
                return head.index(n)
        return None

    ix = {k: col(*v) for k, v in {
        "id": ("Id",), "booked": ("Bokføringsdag",), "trade": ("Handelsdag",),
        "portfolio": ("Portefølje",), "type": ("Transaksjonstype",), "name": ("Verdipapir",),
        "isin": ("ISIN",), "units": ("Antall",), "price": ("Kurs",),
        "fees": ("Totale Avgifter", "Totale avgifter", "Kurtasje"), "amount": ("Beløp",),
        "text": ("Transaksjonstekst",), "void": ("Makuleringsdato",),
        "ver": ("Verifikationsnummer", "Verifikasjonsnummer"),
    }.items()}
    if ix["type"] is None or ix["amount"] is None:
        return [], ["kjenner ikke igjen kolonnene (mangler Transaksjonstype eller Beløp)"]
    events, warnings, unknown = [], [], {}

    def get(r, k):
        i = ix[k]
        return r[i].strip() if i is not None and i < len(r) else ""

    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        if get(r, "void"):
            continue  # makulert
        t = get(r, "type").upper()
        typ = CSV_TYPES.get(t)
        if not typ:
            unknown[t] = unknown.get(t, 0) + 1
            continue
        date = no_date(get(r, "trade") or get(r, "booked")) if typ in ("BUY", "SELL") \
            else no_date(get(r, "booked") or get(r, "trade"))
        amount = no_number(get(r, "amount"))
        isin = get(r, "isin") or None
        ext = get(r, "id") or get(r, "ver") or ("h:" + hashlib.sha256(delim.join(r).encode()).hexdigest()[:16])
        portfolio = get(r, "portfolio")
        ev = {"date": date, "account": account or (f"Nordnet {portfolio}" if portfolio else "Nordnet"),
              "type": typ, "isin": isin, "name": get(r, "name") or None,
              "units": abs(no_number(get(r, "units")) or 0) or None, "price": no_number(get(r, "price")),
              "fee": no_number(get(r, "fees")), "amount": amount, "currency": "NOK",
              "source": "nordnet", "ext_id": ext, "note": get(r, "text") or t.capitalize()}
        if typ in ("TRANSFER_IN", "TRANSFER_OUT"):
            ev["amount"] = 0.0
        if not date:
            warnings.append(f"rad {ext}: mangler dato")
            continue
        events.append(ev)
    for t, n in sorted(unknown.items()):
        warnings.append(f"ukjent transaksjonstype «{t}» ({n} rader) ble hoppet over")
    return events, warnings


# --- Tally-PWA-en, sikkerhetskopien («Eksporter» i den gamle appen) -----------

def tally_json(data, account=None):
    """Den gamle PWA-ens hovedbok (LedgerState v2, tally-backup-*.json), så
    det som bare finnes i en nettleser, kan flyttes hjem. Der er beløpet på
    handler uten fortegn og kurtasjen egen; her er beløpet kontantbeløpet."""
    import json
    state = json.loads(data if isinstance(data, str) else _decode(data))
    accounts = {a["id"]: a.get("name") or a["id"] for a in state.get("accounts", [])}
    inst = {i["isin"]: i for i in state.get("instruments", [])}
    events, warnings = [], []
    for e in state.get("events", []):
        t = e.get("type")
        acct = account or accounts.get(e.get("accountId")) or "Tally"
        i = inst.get(e.get("isin") or "", {})
        ticker = i.get("ticker") or ""
        ev = {"date": (e.get("date") or "")[:10], "account": acct, "isin": e.get("isin"),
              "symbol": (ticker if "." in ticker else ticker + ".OL") if ticker else None,
              "name": i.get("name"), "currency": "NOK", "source": "tally-pwa",
              "ext_id": e.get("id"), "note": e.get("notes") or e.get("description")}
        amount = float(e.get("amount") or 0)
        fee = float(e.get("fee") or 0)
        if t in ("TRADE_BUY", "TRADE_SELL"):
            ev.update(type="BUY" if t == "TRADE_BUY" else "SELL", units=e.get("quantity"),
                      price=e.get("pricePerShare"), fee=e.get("fee"),
                      amount=-(amount + fee) if t == "TRADE_BUY" else amount - fee)
        elif t == "DIVIDEND":
            ev.update(type="DIVIDEND", amount=amount, units=e.get("quantity"))
            if e.get("withholdingTax"):
                events.append({**ev, "type": "TAX", "amount": -abs(float(e["withholdingTax"])),
                               "ext_id": f"{e.get('id')}:skatt"})
        elif t == "FEE":
            ev.update(type="FEE", amount=-abs(amount), isin=None, symbol=None, name=None)
        elif t in ("CASH_IN", "CASH_OUT"):
            ev.update(type=t, amount=abs(amount) if t == "CASH_IN" else -abs(amount),
                      isin=None, symbol=None, name=None)
        else:
            warnings.append(f"ukjent hendelsestype «{t}» ble hoppet over")
            continue
        if e.get("source") == "AUTO":
            ev["note"] = (ev["note"] or "") + " (utbytte registrert automatisk av PWA-en)"
        events.append(ev)
    return events, warnings


# --- VPS Investortjenester, transaksjonseksporten (XLSX) ------------------

def xlsx_rows(data, prefer="transaction"):
    """Første ark (eller arket som heter noe med «transaction») som lister av
    dict per rad, med første rad som overskrifter. Bare standardbiblioteket:
    en XLSX er en zip med XML, og vi trenger bare verdiene."""
    import base64
    import zipfile
    import xml.etree.ElementTree as ET
    if isinstance(data, str):  # over MCP kommer binærfiler som base64
        data = base64.b64decode(data)
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "p": "http://schemas.openxmlformats.org/package/2006/relationships"}
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in
            ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("p:Relationship", ns)}
    sheets = [(s.get("name"), rels[s.get(f"{{{ns['r']}}}id")]) for s in wb.find("m:sheets", ns)]
    name, target = next((s for s in sheets if prefer in s[0].lower()), sheets[0])
    target = target.lstrip("/")
    path = target if target.startswith("xl/") else "xl/" + target
    grid = []
    for row in ET.fromstring(z.read(path)).iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v, t = c.find("m:v", ns), c.get("t")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
            elif v is None:
                val = None
            elif t in ("str", "e"):
                val = v.text
            elif t == "b":
                val = v.text == "1"
            else:
                val = float(v.text)
            cells[idx - 1] = val
        if cells:
            grid.append([cells.get(i) for i in range(max(cells) + 1)])
    if not grid:
        return []
    head = [str(h).strip() if h is not None else "" for h in grid[0]]
    return [{h: (r[i] if i < len(r) else None) for i, h in enumerate(head) if h} for r in grid[1:]]


def _excel_date(v):
    import datetime
    if isinstance(v, float):
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))).isoformat()
    return no_date(str(v or "").strip())


def vps_xlsx(data, account=None):
    """Transaksjonene fra VPS Investortjenester (samme kolonner som den gamle
    PWA-en leste: ISIN, Trade date, Volume, Price, Amount, Fees, Security,
    Transfer type, VPS serial number). Fortegnet på Volume avgjør kjøp eller
    salg. En rad uten pris og beløp er en flytting av papirer, ikke en handel,
    og flyttes uten kostpris (hovedboka advarer), slik at beholdningen stemmer.
    Formatet er IKKE prøvd mot eierens egen fil ennå."""
    events, warnings = [], []
    for n, row in enumerate(xlsx_rows(data), start=2):
        isin = str(row.get("ISIN") or "").strip()
        volume = float(row.get("Volume") or 0)
        date = _excel_date(row.get("Trade date") or row.get("Settled date"))
        if not isin or not volume or not date:
            continue
        price = abs(float(row.get("Price") or 0))
        amount = abs(float(row.get("Amount") or 0))
        fee = abs(float(row.get("Fees") or 0))
        units = abs(volume)
        serial = str(row.get("VPS serial number") or "").strip().removesuffix(".0")
        ev = {"date": date, "account": account or "VPS", "isin": isin,
              "name": str(row.get("Security") or "").strip() or None, "units": units,
              "currency": str(row.get("Currency code") or "NOK").strip() or "NOK",
              "source": "vps", "ext_id": serial or hashlib.sha1(
                  f"{n}|{isin}|{date}|{volume}|{amount}".encode()).hexdigest()[:16]}
        if not price and not amount:
            ev.update(type="TRANSFER_IN" if volume > 0 else "TRANSFER_OUT", amount=0)
        else:
            price = price or amount / units
            gross = amount or units * price
            ev.update(type="BUY" if volume > 0 else "SELL", price=price, fee=fee or None,
                      amount=-(gross + fee) if volume > 0 else gross - fee)
        events.append(ev)
    return events, warnings


IMPORTERS = {"nordnet-pdf": nordnet_pdf, "nordnet-csv": nordnet_csv, "tally-json": tally_json,
             "vps-xlsx": vps_xlsx}

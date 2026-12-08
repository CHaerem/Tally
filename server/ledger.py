"""Investeringshovedboka: hendelser inn, beholdning og avkastning ut.

Idéen er Tallys fra starten (mvp.md): avkastning lagres aldri, den regnes
alltid ut av hendelsene. Denne modulen er ren: ingen database, ingen nett.
banksync.py lagrer hendelsene og kursene og kaller funksjonene her.

En hendelse er en dict med disse feltene (mangler et felt, er det None):

  id, date (ÅÅÅÅ-MM-DD), account (f.eks. «Nordnet ASK»), type,
  isin, symbol (Yahoo-symbolet), name, units, price, amount, fee, currency

`amount` er kontantbeløpet i NOK sett fra kontoen, med fortegn: et kjøp er
negativt (inkludert kurtasje), et salg, utbytte og innskudd er positivt.
`units` er alltid positiv, bortsett fra ved SPLIT, der den er endringen.

Typene:

  BUY, SELL            kjøp og salg (FIFO: eldste kjøp selges først)
  DIVIDEND             utbytte
  RETURN_OF_CAPITAL    tilbakebetaling av innbetalt kapital: senker
                       kostprisen på beholdningen i stedet for å være
                       inntekt; det som går under null, er gevinst
  TAX                  kildeskatt o.l. (negativ), knyttet til et papir
  FEE                  gebyr og plattformavgift (negativ)
  INTEREST             rente på kontantene (positiv eller negativ)
  CASH_IN, CASH_OUT    innskudd og uttak (penger inn og ut av kontoen)
  SPLIT                splitt eller spleis: `units` er endringen
  TRANSFER_IN          papirer flyttet inn med kostpris (`price` per andel)
  TRANSFER_OUT         papirer flyttet ut (FIFO, uten gevinst)
"""

import datetime as dt

TYPES = ("BUY", "SELL", "DIVIDEND", "RETURN_OF_CAPITAL", "TAX", "FEE", "INTEREST",
         "CASH_IN", "CASH_OUT", "SPLIT", "TRANSFER_IN", "TRANSFER_OUT")
# Typene som angår et bestemt papir og derfor trenger isin, symbol eller navn.
SECURITY_TYPES = ("BUY", "SELL", "DIVIDEND", "RETURN_OF_CAPITAL", "SPLIT",
                  "TRANSFER_IN", "TRANSFER_OUT")
STALE_DAYS = 7
EPS = 1e-9


def key(e):
    """Papirets nøkkel: ISIN er primærnøkkelen (som i Tally), ellers symbol
    eller navn, så et unotert papir uten ISIN også kan føres."""
    return e.get("isin") or e.get("symbol") or e.get("name") or ""


def _num(x):
    return float(x) if x not in (None, "") else None


def _cost(e):
    """Hva et kjøp kostet i NOK, med kurtasje."""
    if e.get("amount") is not None:
        return -float(e["amount"])
    return float(e["units"]) * float(e["price"]) + float(e.get("fee") or 0)


def _proceeds(e):
    """Hva et salg ga i NOK, etter kurtasje."""
    if e.get("amount") is not None:
        return float(e["amount"])
    return float(e["units"]) * float(e["price"]) - float(e.get("fee") or 0)


def xirr(flows):
    """Årlig internrente for [(dato, beløp)] der negativt er penger inn i
    investeringen. Newton først, halvering som reserve. None hvis den ikke
    finnes (bare inn eller bare ut). Samme definisjon som Excels XIRR."""
    flows = sorted((d if isinstance(d, dt.date) else dt.date.fromisoformat(d), a)
                   for d, a in flows if a)
    if len(flows) < 2 or all(a > 0 for _, a in flows) or all(a < 0 for _, a in flows):
        return None
    t0 = flows[0][0]
    ys = [((d - t0).days / 365.0, a) for d, a in flows]

    def npv(r):
        return sum(a / (1 + r) ** y for y, a in ys)

    def dnpv(r):
        return sum(-y * a / (1 + r) ** (y + 1) for y, a in ys)

    r = 0.1
    for _ in range(100):
        try:
            f, df = npv(r), dnpv(r)
        except (OverflowError, ZeroDivisionError):
            break
        if abs(f) < 1e-7:
            return r
        if df == 0:
            break
        nr = r - f / df
        if nr <= -0.9999 or nr > 100:
            break
        if abs(nr - r) < 1e-10:
            return nr
        r = nr
    lo, hi = -0.9999, 100.0
    try:
        flo, fhi = npv(lo), npv(hi)
    except OverflowError:
        return None
    if flo * fhi > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if abs(fm) < 1e-7:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def replay(events):
    """Går gjennom hendelsene i datoorden og gir (beholdning, realisert,
    advarsler). Beholdningen er nøklet på (konto, papir) og har FIFO-loddene.
    Realisert er én rad per salg (og per tilbakebetaling som går under null)."""
    events = sorted(events, key=lambda e: (e["date"], e.get("id") or 0))
    pos = {}
    realized = []
    warnings = []

    def get(e):
        k = (e["account"], key(e))
        if k not in pos:
            pos[k] = {"account": e["account"], "key": key(e), "isin": None, "symbol": None,
                      "name": None, "lots": [], "dividends": 0.0, "tax": 0.0,
                      "return_of_capital": 0.0, "realized": 0.0, "flows": [],
                      "first_date": e["date"]}
        p = pos[k]
        for f in ("isin", "symbol", "name"):
            if e.get(f):
                p[f] = e[f]
        return p

    def units_of(p):
        return sum(lot["units"] for lot in p["lots"])

    for e in events:
        t = e["type"]
        if t not in SECURITY_TYPES and not (t == "TAX" and key(e)):
            continue
        if not key(e):
            warnings.append({"level": "feil", "events": [e.get("id")],
                             "message": f"{t} {e['date']} mangler papir (isin, symbol eller navn)"})
            continue
        p = get(e)
        units = _num(e.get("units"))
        if t in ("BUY", "TRANSFER_IN"):
            if not units or (t == "BUY" and e.get("amount") is None and e.get("price") is None):
                warnings.append({"level": "feil", "events": [e.get("id")],
                                 "message": f"{t} {e['date']} {p['name'] or p['key']} mangler antall eller beløp"})
                continue
            cost = _cost(e) if t == "BUY" else units * float(e.get("price") or 0)
            if t == "TRANSFER_IN" and not e.get("price"):
                warnings.append({"level": "advarsel", "events": [e.get("id")],
                                 "message": f"{p['name'] or p['key']} flyttet inn uten kostpris; gevinsten blir for høy"})
            p["lots"].append({"date": e["date"], "units": units, "cost": cost})
            p["flows"].append((e["date"], -cost))
            if t == "BUY" and e.get("fee") is None and e.get("amount") is None:
                warnings.append({"level": "info", "events": [e.get("id")],
                                 "message": f"kjøp {e['date']} {p['name'] or p['key']} uten kjent kurtasje"})
        elif t in ("SELL", "TRANSFER_OUT"):
            if not units:
                warnings.append({"level": "feil", "events": [e.get("id")],
                                 "message": f"{t} {e['date']} {p['name'] or p['key']} mangler antall"})
                continue
            held = units_of(p)
            if units > held + EPS:
                warnings.append({"level": "feil", "events": [e.get("id")],
                                 "message": f"{t} {e['date']} {p['name'] or p['key']}: {units:g} andeler, "
                                            f"men beholdningen er {held:g}. Mangler et kjøp?"})
            left, basis = units, 0.0
            while left > EPS and p["lots"]:
                lot = p["lots"][0]
                take = min(left, lot["units"])
                share = lot["cost"] * take / lot["units"]
                basis += share
                lot["units"] -= take
                lot["cost"] -= share
                left -= take
                if lot["units"] <= EPS:
                    p["lots"].pop(0)
            if t == "SELL":
                proceeds = _proceeds(e)
                gain = proceeds - basis
                p["realized"] += gain
                p["flows"].append((e["date"], proceeds))
                realized.append({"date": e["date"], "account": p["account"], "key": p["key"],
                                 "name": p["name"], "kind": "salg", "units": units,
                                 "proceeds": round(proceeds, 2), "cost": round(basis, 2),
                                 "gain": round(gain, 2), "event": e.get("id")})
            else:
                # Ut av kontoen uten salg: kostprisen følger med papirene.
                p["flows"].append((e["date"], basis))
        elif t == "DIVIDEND":
            amt = float(e.get("amount") or 0)
            p["dividends"] += amt
            p["flows"].append((e["date"], amt))
        elif t == "TAX":
            amt = float(e.get("amount") or 0)
            p["tax"] += amt
            p["flows"].append((e["date"], amt))
        elif t == "RETURN_OF_CAPITAL":
            amt = float(e.get("amount") or 0)
            p["return_of_capital"] += amt
            p["flows"].append((e["date"], amt))
            total = sum(lot["cost"] for lot in p["lots"])
            if total <= EPS:
                excess = amt
            else:
                excess = max(0.0, amt - total)
                f = min(amt, total) / total
                for lot in p["lots"]:
                    lot["cost"] -= lot["cost"] * f
            if excess > EPS:
                p["realized"] += excess
                realized.append({"date": e["date"], "account": p["account"], "key": p["key"],
                                 "name": p["name"], "kind": "tilbakebetaling over kostpris",
                                 "units": 0, "proceeds": round(excess, 2), "cost": 0.0,
                                 "gain": round(excess, 2), "event": e.get("id")})
        elif t == "SPLIT":
            if not units:
                continue
            held = units_of(p)
            if held <= EPS:
                warnings.append({"level": "feil", "events": [e.get("id")],
                                 "message": f"splitt {e['date']} {p['name'] or p['key']} uten beholdning"})
                continue
            f = (held + units) / held
            for lot in p["lots"]:
                lot["units"] *= f
    return pos, realized, warnings


def portfolio(events, prices, today=None):
    """Beholdning, verdi og avkastning per papir, per konto og totalt.

    `prices` er {symbol: {"price": kurs i NOK, "date": ÅÅÅÅ-MM-DD}}; papirer
    uten kurs får verdi None og en advarsel, og telles ikke i totalene."""
    today = today or dt.date.today()
    pos, realized, warnings = replay(events)
    for e in events:
        if e["date"] > today.isoformat():
            warnings.append({"level": "advarsel", "events": [e.get("id")],
                             "message": f"{e['type']} er datert fram i tid ({e['date']})"})
    holdings = []
    accounts = {}
    for (account, k), p in sorted(pos.items()):
        units = sum(lot["units"] for lot in p["lots"])
        cost = sum(lot["cost"] for lot in p["lots"])
        q = prices.get(p["symbol"]) if p["symbol"] else None
        value = None
        if units > EPS:
            if not p["symbol"]:
                warnings.append({"level": "advarsel", "events": [],
                                 "message": f"{p['name'] or k} i {account} har ikke Yahoo-symbol, så verdien er ukjent"})
            elif not q:
                warnings.append({"level": "advarsel", "events": [],
                                 "message": f"ingen kurs for {p['symbol']} ({p['name'] or k})"})
            else:
                value = units * q["price"]
                age = (today - dt.date.fromisoformat(q["date"])).days
                if age > STALE_DAYS:
                    warnings.append({"level": "info", "events": [],
                                     "message": f"kursen for {p['symbol']} er {age} dager gammel"})
        flows = list(p["flows"])
        if value:
            flows.append((today.isoformat(), value))
        h = {
            "account": account, "key": k, "isin": p["isin"], "symbol": p["symbol"], "name": p["name"],
            "units": round(units, 6), "cost": round(cost, 2),
            "avg_cost": round(cost / units, 4) if units > EPS else None,
            "price": q["price"] if q else None, "price_date": q["date"] if q else None,
            "value": round(value, 2) if value is not None else None,
            "unrealized": round(value - cost, 2) if value is not None else None,
            "realized": round(p["realized"], 2), "dividends": round(p["dividends"], 2),
            "tax": round(p["tax"], 2), "return_of_capital": round(p["return_of_capital"], 2),
            "first_date": p["first_date"],
            "xirr": xirr(flows) if units <= EPS or value is not None else None,
        }
        # Samlet gevinst: urealisert + realisert + utbytte - skatt. Ukjent
        # når et papir med beholdning mangler kurs.
        if units <= EPS:
            h["total_gain"] = round(h["realized"] + h["dividends"] + h["tax"], 2)
        elif h["unrealized"] is None:
            h["total_gain"] = None
        else:
            h["total_gain"] = round(h["unrealized"] + h["realized"] + h["dividends"] + h["tax"], 2)
        holdings.append(h)
        a = accounts.setdefault(account, {"account": account, "value": 0.0, "cost": 0.0,
                                          "unvalued": 0, "flows": [], "cash_flows": [],
                                          "cash": 0.0, "fees": 0.0, "interest": 0.0,
                                          "deposits": 0.0, "withdrawals": 0.0})
        if units > EPS:
            if value is None:
                a["unvalued"] += 1
            else:
                a["value"] += value
            a["cost"] += cost
        a["flows"] += p["flows"]
    for e in sorted(events, key=lambda e: e["date"]):
        a = accounts.setdefault(e["account"], {"account": e["account"], "value": 0.0, "cost": 0.0,
                                               "unvalued": 0, "flows": [], "cash_flows": [],
                                               "cash": 0.0, "fees": 0.0, "interest": 0.0,
                                               "deposits": 0.0, "withdrawals": 0.0})
        amt = float(e.get("amount") or 0)
        if e["type"] not in ("TRANSFER_IN", "TRANSFER_OUT", "SPLIT"):
            a["cash"] += amt
        if e["type"] == "FEE":
            a["fees"] += amt
            a["flows"].append((e["date"], amt))
        elif e["type"] == "INTEREST":
            a["interest"] += amt
            a["flows"].append((e["date"], amt))
        elif e["type"] == "TAX" and not key(e):
            a["flows"].append((e["date"], amt))
        elif e["type"] == "CASH_IN":
            a["deposits"] += amt
            a["cash_flows"].append((e["date"], -amt))
        elif e["type"] == "CASH_OUT":
            a["withdrawals"] += -amt
            a["cash_flows"].append((e["date"], -amt))
    out = []
    for a in accounts.values():
        r = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()
             if k not in ("flows", "cash_flows")}
        # To mål på avkastning. Papirene: kjøp, salg, utbytte, gebyrer og
        # verdien i dag (virker uten innskuddene). Kontoen: innskudd og uttak
        # mot verdien pluss kontanter i dag (riktigst når innskuddene er ført).
        r["xirr_securities"] = xirr(a["flows"] + [(today.isoformat(), a["value"])]) if not a["unvalued"] else None
        if a["cash_flows"]:
            r["xirr_account"] = (xirr(a["cash_flows"] + [(today.isoformat(), a["value"] + a["cash"])])
                                 if not a["unvalued"] else None)
            if a["cash"] < -1:
                warnings.append({"level": "advarsel", "events": [],
                                 "message": f"{a['account']}: kontantsaldoen blir negativ ({a['cash']:.0f}); "
                                            "mangler et innskudd?"})
        else:
            r["xirr_account"] = None
        out.append(r)
    total_flows = [f for a in accounts.values() for f in a["flows"]]
    value = sum(a["value"] for a in accounts.values())
    unvalued = sum(a["unvalued"] for a in accounts.values())
    total = {
        "value": round(value, 2),
        "cost": round(sum(a["cost"] for a in accounts.values()), 2),
        "unvalued": unvalued,
        "dividends": round(sum(h["dividends"] for h in holdings), 2),
        "realized": round(sum(h["realized"] for h in holdings), 2),
        "xirr": xirr(total_flows + [(today.isoformat(), value)]) if not unvalued else None,
    }
    return {"as_of": today.isoformat(), "total": total, "accounts": out,
            "holdings": holdings, "realized": realized, "warnings": warnings}


def gains_by_year(events, year=None):
    """Realisert gevinst og tap (FIFO), utbytte, skatt og tilbakebetalinger
    per år. Grunnlag å kontrollere skattemeldingen mot, ikke en skatteberegning:
    ASK skattlegges først ved uttak, og fritaksmetoden og skjermingsfradrag
    er ikke med."""
    _, realized, _ = replay(events)
    years = {}

    def y(d):
        return years.setdefault(d[:4], {"year": d[:4], "gains": 0.0, "losses": 0.0, "net": 0.0,
                                        "dividends": 0.0, "tax": 0.0, "return_of_capital": 0.0,
                                        "sales": []})

    for r in realized:
        b = y(r["date"])
        if r["gain"] >= 0:
            b["gains"] += r["gain"]
        else:
            b["losses"] += r["gain"]
        b["net"] += r["gain"]
        b["sales"].append(r)
    for e in events:
        if e["type"] == "DIVIDEND":
            y(e["date"])["dividends"] += float(e.get("amount") or 0)
        elif e["type"] == "TAX":
            y(e["date"])["tax"] += float(e.get("amount") or 0)
        elif e["type"] == "RETURN_OF_CAPITAL":
            y(e["date"])["return_of_capital"] += float(e.get("amount") or 0)
    out = []
    for k in sorted(years):
        b = years[k]
        for f in ("gains", "losses", "net", "dividends", "tax", "return_of_capital"):
            b[f] = round(b[f], 2)
        out.append(b)
    if year:
        out = [b for b in out if b["year"] == str(year)]
    return out


def value_at(events, series, day):
    """Verdien per konto på en tidligere dato: hendelsene fram til dagen,
    ganger siste kurs på eller før dagen. `series` er {symbol: [(dato,
    kurs i NOK)]} sortert på dato. Gir ({konto: verdi}, {konto: papirer uten
    kurs}). Brukes til å fylle formuen bakover, så målene får et tempo fra
    første dag i stedet for etter et år."""
    import bisect
    day = day if isinstance(day, str) else day.isoformat()
    pos, _, _ = replay([e for e in events if e["date"] <= day])
    values, missing = {}, {}
    for (account, _k), p in pos.items():
        units = sum(lot["units"] for lot in p["lots"])
        if units <= EPS:
            continue
        s = series.get(p["symbol"]) or []
        i = bisect.bisect_right([d for d, _ in s], day)
        if not p["symbol"] or i == 0:
            missing[account] = missing.get(account, 0) + 1
            continue
        values[account] = values.get(account, 0.0) + units * s[i - 1][1]
    return values, missing

"""Sidene eieren ser: Mål, Formue, Måned og Spør.

Rene funksjoner fra ferdig regnede tall til HTML. Ingenting regnes ut her
som ikke allerede står i svarene fra banksync (goals_now, net_worth,
month_summary, anomalies): koden regner, sidene viser. Ingen eksterne
ressurser, så siden virker på telefonen over tailnettet og ingenting hentes
utenfra.

Sidene virker uten JavaScript. Det lille skriptet nederst (APP_JS) legger
bare til det som gjør dem mer som en app: grafen kan dras i, og svaret i
«Spør» kommer løpende. Det viser tekst serveren har laget, og regner ikke.
"""

import datetime as dt
import functools
import html
import json
import re
import struct
import zlib
from urllib.parse import quote

MONTHS = ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august",
          "september", "oktober", "november", "desember")

CSS = """
:root{--bg:#f5f0e8;--card:#fbf8f2;--ink:#2b2520;--muted:#6b6258;--line:#e4dccf;--accent:#da7756;
--fill:#eadfd0;--neg:#9a3412}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 Inter,system-ui,-apple-system,sans-serif;
font-variant-numeric:tabular-nums}
main{max-width:30rem;margin:0 auto;padding:1.5rem 1.25rem 6rem;display:flex;flex-direction:column;gap:1.5rem}
header{display:flex;justify-content:space-between;align-items:baseline}
header b{font-size:1.1rem;letter-spacing:-.01em}
a{color:inherit}
.muted{color:var(--muted)}.small{font-size:.82rem}
.label{font-size:.8rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin:0}
h1{margin:.2rem 0;font-size:2.9rem;line-height:1.05;letter-spacing:-.03em}
h1.mid{font-size:2.3rem}
.bar{height:10px;border-radius:5px;background:var(--line);overflow:hidden;margin-top:.6rem}
.bar i{display:block;height:100%;border-radius:5px;background:var(--accent)}
.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.75rem}
.cards.three{grid-template-columns:repeat(3,minmax(0,1fr))}
.card{background:var(--card);border-radius:14px;padding:.8rem 1rem}
.card b{display:block;font-size:1.05rem;font-weight:600}
svg.chart{display:block;width:100%;height:110px}
.rows>*{display:flex;justify-content:space-between;gap:1rem;padding:.7rem 0;border-top:1px solid var(--line)}
.rows b{font-weight:600;white-space:nowrap}
.neg{color:var(--neg)}
details>summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;gap:1rem;
padding:.7rem 0;border-top:1px solid var(--line)}
details>summary::-webkit-details-marker{display:none}
details .rows{padding-left:1rem;font-size:.9rem}
.cat{padding:.55rem 0;border-top:1px solid var(--line)}
.cat div{display:flex;justify-content:space-between;gap:1rem}
.cat .bar{height:6px;margin-top:.35rem}
.pager{display:flex;justify-content:space-between;align-items:center}
.pager a{min-width:44px;min-height:44px;display:flex;align-items:center;justify-content:center;
text-decoration:none;font-size:1.3rem}
nav{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);
padding-bottom:env(safe-area-inset-bottom)}
nav div{max-width:30rem;margin:0 auto;display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr)}
nav a{height:60px;display:flex;align-items:center;justify-content:center;text-decoration:none;
font-size:.9rem;color:var(--muted)}
nav a[aria-current]{color:var(--ink);font-weight:700;box-shadow:inset 0 3px 0 var(--accent)}
form.ask{display:flex;gap:.5rem;align-items:flex-end}
form.ask input,form.ask textarea{flex:1;min-width:0;font:inherit;color:inherit;background:var(--card);
border:1px solid var(--line);border-radius:12px;padding:.7rem .9rem;min-height:44px;resize:vertical}
form.ask input:focus,form.ask textarea:focus{outline:2px solid var(--accent);outline-offset:1px}
form.ask button{font:inherit;font-weight:600;color:#fff;background:var(--accent);border:0;border-radius:12px;
padding:0 1.1rem;min-height:44px;cursor:pointer}
.chips{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.75rem}
.chips a{font-size:.85rem;text-decoration:none;background:var(--card);border:1px solid var(--line);
border-radius:999px;padding:.4rem .8rem}
.answer{background:var(--card);border-radius:14px;padding:1rem 1.1rem}
.answer p,.answer ul{margin:.6rem 0 0}.answer ul{padding-left:1.2rem}
.answer .q{margin:0;font-weight:600}
.wait{color:var(--muted);font-style:italic}
details .answer{margin:.2rem 0 .8rem}
[hidden]{display:none!important}
.scrub{position:relative;touch-action:pan-y;-webkit-user-select:none;user-select:none;
-webkit-touch-callout:none}
.scrub output{display:block;margin-top:.4rem;min-height:1.2em}
.cursor{position:absolute;top:0;height:110px;width:0;border-left:1px solid var(--muted);pointer-events:none}
.cursor::after{content:"";position:absolute;left:-5.5px;top:var(--y);width:10px;height:10px;margin-top:-5px;
border-radius:50%;background:var(--accent);box-shadow:0 0 0 2px var(--bg)}
@view-transition{navigation:auto}
nav{view-transition-name:nav}
::view-transition-group(root){animation-duration:.18s}
@media (prefers-reduced-motion:reduce){@view-transition{navigation:none}}
"""

# Hodet som gjør at siden kan legges på hjemskjermen og åpnes som en app,
# uten adresselinje. Ikonet og manifestet lages her, ingenting hentes utenfra.
APP_HEAD = ("<link rel=manifest href=/manifest.webmanifest>"
            "<link rel=apple-touch-icon href=/icon-180.png>"
            "<meta name=theme-color content=#f5f0e8>"
            "<meta name=mobile-web-app-capable content=yes>"
            "<meta name=apple-mobile-web-app-capable content=yes>"
            "<meta name=apple-mobile-web-app-title content=Tally>"
            "<script src=/app.js defer></script>")

# Det eneste skriptet. Uten det virker alt som før: grafen står stille, og
# «Spør» laster siden på nytt til svaret er der.
APP_JS = r"""(function () {
  // Grafen: dra en finger (eller pek) for å se verdien på en dato.
  document.querySelectorAll('.scrub').forEach(function (w) {
    var pts = JSON.parse(w.dataset.pts), out = w.querySelector('output'), cur = w.querySelector('.cursor');
    var idle = out.textContent;
    out.hidden = false;
    function show(e) {
      var r = w.getBoundingClientRect();
      var i = Math.round((e.clientX - r.left) / r.width * (pts.length - 1));
      var p = pts[Math.max(0, Math.min(pts.length - 1, i))];
      cur.style.left = p[0] + '%';
      cur.style.setProperty('--y', p[1] + '%');
      cur.hidden = false;
      out.textContent = p[2];
    }
    function hide() { cur.hidden = true; out.textContent = idle; }
    w.addEventListener('pointerdown', show);
    w.addEventListener('pointermove', function (e) { if (e.pointerType === 'mouse' || e.buttons) show(e); });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (t) { w.addEventListener(t, hide); });
  });

  // «Spør»: hent svaret mens det skrives, i stedet for å laste siden på nytt.
  var box = document.querySelector('#svar[data-wait]');
  if (box) {
    (function tick() {
      fetch('/spor/svar', { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          box.innerHTML = d.html;
          if (d.waiting) setTimeout(tick, 250); else box.removeAttribute('data-wait');
        })
        .catch(function () { setTimeout(tick, 2000); });
    })();
  }
})();
"""

# Hva Claude leser akkurat nå, vist mens svaret ventes.
ASK_READING = {
    "status": "samtykkene", "accounts": "kontoene", "month_summary": "månedssammendraget",
    "transactions": "transaksjonene", "recurring": "de faste trekkene", "anomalies": "avvikene",
    "net_worth": "formuen", "portfolio": "porteføljen", "gains": "gevinstene", "goals": "målene",
    "ledger": "hovedboka", "reference": "veiledningen", "changes": "endringsloggen",
}

TABS = (("/", "Mål"), ("/formue", "Formue"), ("/maned", "Måned"))
ASK_TAB = ("/spor", "Spør")
# Forslag som fyller ut feltet på «Spør» (lenker, ingen JavaScript).
ASK_EXAMPLES = ("Hva brukte jeg mest på forrige måned?", "Hvordan ligger jeg an til målet?",
                "Hvilke faste trekk har endret pris?")


def esc(s):
    return html.escape(str(s if s is not None else ""))


def kr(x, unit=" kr"):
    """Hele kroner med hardt mellomrom som tusenskille og ekte minustegn."""
    if x is None:
        return "–"
    s = f"{abs(round(x)):,}".replace(",", " ")
    return ("−" if round(x) < 0 else "") + s + unit


def pct(x):
    return "–" if x is None else f"{round(x * 100)} %"


def month_name(ym):
    return f"{MONTHS[int(ym[5:7]) - 1]} {ym[:4]}"


def day_month(iso):
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.day}. {MONTHS[d.month - 1]}"


def shell(active, body, today, ask=False, head=""):
    """Rammen rundt hver side. `ask` viser fanen «Spør» (når tjenesten har
    Claude satt opp); `head` er ekstra i hodet, f.eks. en ny lasting."""
    nav = "".join(f"<a href='{href}'{' aria-current=page' if href == active else ''}>{name}</a>"
                  for href, name in TABS + ((ASK_TAB,) if ask else ()))
    return ("<!doctype html><html lang=nb><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<meta name=referrer content=same-origin>{APP_HEAD}{head}<title>Tally</title>"
            f"<style>{CSS}</style><main><header><b>Tally</b>"
            f"<span class='muted small'>{esc(day_month(today))} · <a href=/oppsett>Oppsett</a></span></header>"
            f"{body}</main><nav><div>{nav}</div></nav></html>")


def manifest():
    """Web-manifestet: navn, farger og ikoner for «Legg til på Hjem-skjerm»."""
    return json.dumps({
        "name": "Tally", "short_name": "Tally", "lang": "nb", "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#f5f0e8", "theme_color": "#f5f0e8",
        "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in ICON_SIZES],
    }, ensure_ascii=False)


ICON_SIZES = (180, 512)


@functools.lru_cache(maxsize=None)
def icon_png(size):
    """App-ikonet som PNG: fire streker og én på skrå (tellestreker) i krem
    på terrakotta. Tegnet her med avstand til linjestykker, så serveren
    trenger verken bildefiler eller et bildebibliotek."""
    bg, fg = (0xda, 0x77, 0x56), (0xfb, 0xf8, 0xf2)
    marks = [((x, .28), (x, .72)) for x in (.29, .43, .57, .71)] + [((.17, .66), (.83, .34))]
    marks = [((ax * size, ay * size), (bx * size, by * size)) for (ax, ay), (bx, by) in marks]
    half = .032 * size
    rows = []
    for y in range(size):
        row = bytearray([0])
        py = y + .5
        for x in range(size):
            px, d = x + .5, size
            for (ax, ay), (bx, by) in marks:
                vx, vy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / (vx * vx + vy * vy)))
                d = min(d, ((px - ax - t * vx) ** 2 + (py - ay - t * vy) ** 2) ** .5)
            k = max(0.0, min(1.0, half - d + .5))  # myk kant, én piksel bred
            row += bytes(round(b + (f - b) * k) for b, f in zip(bg, fg))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def chart(values, label, texts=None):
    """Linje med fylt flate under. Skalert mellom laveste og høyeste verdi,
    med litt luft, så en jevn stigning ikke ser flat ut. Med `texts` (én
    ferdig tekst per verdi) kan grafen dras i: skriptet viser teksten for
    punktet under fingeren."""
    keep = [i for i, v in enumerate(values) if v is not None]
    vals = [values[i] for i in keep]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    w, h, top = 342, 110, 8
    pts = [(round(i * w / (len(vals) - 1), 1), round(top + (h - top - 2) * (1 - (v - lo) / span), 1))
           for i, v in enumerate(vals)]
    line = " ".join(f"{'M' if i == 0 else 'L'}{x} {y}" for i, (x, y) in enumerate(pts))
    svg = (f"<svg class=chart role=img aria-label='{esc(label)}' viewBox='0 0 {w} {h}' preserveAspectRatio=none>"
           f"<path d='{line} L{w} {h} L0 {h} Z' fill='var(--fill)'/>"
           f"<path d='{line}' fill=none stroke='var(--accent)' stroke-width=2.5 stroke-linejoin=round "
           "stroke-linecap=round vector-effect=non-scaling-stroke />"
           f"<line x1=0 y1={h - .5} x2={w} y2={h - .5} stroke='var(--line)' vector-effect=non-scaling-stroke />"
           "</svg>")
    if not texts:
        return svg
    data = [[round(x / w * 100, 2), round(y / h * 100, 2), texts[i]] for (x, y), i in zip(pts, keep)]
    return (f"<div class=scrub data-pts='{esc(json.dumps(data, ensure_ascii=False))}'>{svg}"
            "<i class=cursor hidden></i><output class='muted small' hidden>Dra i grafen for å se en dato</output></div>")


def bar(share, label):
    width = max(0, min(100, round((share or 0) * 100)))
    return f"<div class=bar role=img aria-label='{esc(label)}'><i style='width:{width}%'></i></div>"


def primary_goal(goals):
    """Hovedmålet er det største: det er det forsiden handler om."""
    return max(goals, key=lambda g: g.get("target") or 0) if goals else None


def home(goals, month, anomalies, today, ask=False):
    """Forsiden: målet, tempoet og forrige hele måned."""
    g = primary_goal(goals)
    out = []
    if not g:
        out.append("<section><p class=label>Mål</p><p>Ingen mål er lagt inn ennå. Legg inn ett under "
                   "<a href=/oppsett>Oppsett</a>, eller be Claude om det (verktøyet <code>set_goal</code>).</p></section>")
    else:
        when = g.get("projected_date")
        when = f"{MONTHS[int(when[5:7]) - 1]} {when[:4]}" if when else "–"
        pace = g.get("pace_12m") if g.get("pace_12m") is not None else g.get("pace_6m")
        out.append(
            f"<section><p class=label>{esc(g['name'])}</p><h1>{kr(g['current'])}</h1>"
            f"<div class=muted>{pct(g.get('progress'))} av {kr(g['target'])}</div>"
            + bar(g.get("progress"), f"{pct(g.get('progress'))} av målet") + "</section>"
            "<section class=cards>"
            f"<div class=card><span class='muted small'>Tempo siste år</span><b>{kr(pace, ' kr/mnd')}</b></div>"
            f"<div class=card><span class='muted small'>Anslått i mål</span><b>{esc(when)}</b></div>"
            "</section>"
            + chart([p["value"] for p in g.get("series", [])],
                    f"{g['name']}: utvikling ved månedsskiftene"))
        if g.get("needed_per_month") is not None:
            out.append(f"<p class='muted small'>For å nå målet innen {esc(day_month(g['target_date']))} "
                       f"{esc(g['target_date'][:4])} trengs {kr(g['needed_per_month'], ' kr/mnd')}.</p>")
        others = [o for o in goals if o is not g]
        if others:
            rows = "".join(
                f"<div class=cat><div><span>{esc(o['name'])}</span><b>{kr(o['current'])} av {kr(o['target'])}</b></div>"
                + bar(o.get("progress"), f"{pct(o.get('progress'))} av målet") + "</div>" for o in others)
            out.append(f"<section><p class=label>Andre mål</p>{rows}</section>")
    if month:
        own = month.get("own") or {}
        left = own.get("netto", month["totals"].get("netto"))
        rate = own.get("sparerate", month["totals"].get("sparerate"))
        n = len((anomalies or {}).get("items", []))
        out.append(
            f"<section><p class=label>{esc(month_name(month['month']))}</p><div class=rows>"
            f"<div><span>Til overs</span><b>{kr(left)}</b></div>"
            f"<div><span>Sparerate</span><b>{pct(rate)}</b></div>"
            f"<div><span><a href='/maned?m={esc(month['month'])}'>Avvik å se på</a></span><b>{n}</b></div>"
            "</div></section>")
    if ask:
        out.append("<section><form class=ask method=post action=/spor>"
                   f"<input name=q maxlength=800 required autocomplete=off enterkeyhint=send "
                   "aria-label='Spør om økonomien din' placeholder='Spør om økonomien din'>"
                   "<button>Spør</button></form></section>")
    return shell("/", "".join(out), today, ask)


GROUPS = (("Lån", None), ("Pensjon", r"pensjon|ips|egen pensjonskonto"), ("Bolig", r"bolig|leilighet|hus|hytte"),
          ("Eiendeler", r"bil|tesla|båt"), ("Investeringer", r""))


def group_parts(parts):
    """Delene i formuen samlet i grupper. Kontoene fra bankene er «Bank»;
    det som er lagt inn utenfor bankene sorteres på navn, og negativt er lån."""
    groups = {}
    for p in parts:
        if p["kind"] == "konto":
            name = "Bank"
        elif p["value"] < 0:
            name = "Lån"
        else:
            name = next(n for n, rx in GROUPS if rx is not None and re.search(rx, p["name"], re.I))
        groups.setdefault(name, []).append(p)
    order = ["Bank", "Investeringer", "Pensjon", "Bolig", "Eiendeler", "Lån"]
    return [(n, groups[n]) for n in order if n in groups]


def wealth(series, today, ask=False):
    """Formuen: totalen i dag, endringen siden forrige månedsskifte, og delene."""
    if not series:
        return shell("/formue", "<p>Ingen tall ennå.</p>", today, ask)
    now = series[-1]
    out = [f"<section><p class=label>Formue</p><h1 class=mid>{kr(now['total'])}</h1>"]
    if len(series) > 1:
        diff = now["total"] - series[-2]["total"]
        out.append(f"<div class='{'neg' if diff < 0 else 'muted'}'>{'▼' if diff < 0 else '▲'} "
                   f"{kr(abs(diff))} siden {esc(day_month(series[-2]['date']))}</div>")
    out.append("</section>")
    out.append(chart([s["total"] for s in series], "Formue ved månedsskiftene",
                     [f"{day_month(s['date'])} {s['date'][:4]}: {kr(s['total'])}" for s in series]))
    rows = []
    for name, parts in group_parts(now["parts"]):
        total = sum(p["value"] for p in parts)
        inner = "".join(f"<div><span>{esc(p['name'])}</span><span class='{'neg' if p['value'] < 0 else ''}'>"
                        f"{kr(p['value'], '')}</span></div>"
                        for p in sorted(parts, key=lambda p: -abs(p["value"])))
        rows.append(f"<details><summary><span>{esc(name)}</span><b class='{'neg' if total < 0 else ''}'>"
                    f"{kr(total, '')}</b></summary><div class=rows>{inner}</div></details>")
    out.append(f"<section>{''.join(rows)}</section>")
    out.append("<p class='muted small'>Trykk på en linje for å se hva den består av. Bolig og lån er din andel.</p>")
    return shell("/formue", "".join(out), today, ask)


def month_page(month, anomalies, prev, nxt, today, ask=False):
    """Måneden: inn, ut og til overs (eierens andel der felleskontoer er
    satt), forbruket per kategori og avvikene."""
    own = month.get("own") or {}
    tot = month["totals"]
    inn = own.get("inntekt", tot.get("inntekt"))
    ut = own.get("forbruk", tot.get("forbruk"))
    left = own.get("netto", tot.get("netto"))
    rate = own.get("sparerate", tot.get("sparerate"))
    out = [
        "<section class=pager>"
        f"<a href='/maned?m={esc(prev)}' aria-label='Forrige måned'>‹</a>"
        f"<p class=label>{esc(month_name(month['month']))}</p>"
        + (f"<a href='/maned?m={esc(nxt)}' aria-label='Neste måned'>›</a>" if nxt else "<span style='min-width:44px'></span>")
        + "</section>",
        f"<section><p class=label>Til overs</p><h1 class=mid>{kr(left)}</h1>"
        f"<div class=muted>Sparerate {pct(rate)}</div></section>",
        "<section class='cards three'>"
        f"<div class=card><span class='muted small'>Inn</span><b>{kr(inn, '')}</b></div>"
        f"<div class=card><span class='muted small'>Ut</span><b>{kr(abs(ut) if ut is not None else None, '')}</b></div>"
        f"<div class=card><span class='muted small'>Til sparing</span>"
        f"<b>{kr(abs(own.get('sparing', tot.get('sparing')) or 0), '')}</b></div></section>",
    ]
    spend = sorted(((n, c) for n, c in month["categories"].items() if c["type"] == "forbruk" and c["sum"] < 0),
                   key=lambda x: x[1]["sum"])
    if spend:
        top = abs(spend[0][1]["sum"]) or 1
        rows = "".join(
            f"<div class=cat><div><span>{esc(n)}</span><b>{kr(abs(c['sum']), '')}</b></div>"
            + bar(abs(c["sum"]) / top, f"{n}: {kr(abs(c['sum']))}") + "</div>" for n, c in spend)
        note = ("<p class='muted small'>Kategoriene viser hele husholdningens kontoer. Tallene øverst er din andel."
                "</p>" if own.get("shared_accounts") else "")
        out.append(f"<section><p class=label>Forbruk per kategori</p>{rows}{note}</section>")
    items = (anomalies or {}).get("items", [])
    if items:
        rows = "".join(
            f"<div><span>{esc(i['why'].capitalize())}: {esc(i.get('text') or '')}"
            f"<br><span class='muted small'>{esc(day_month(i['booking_date']))}</span></span>"
            f"<b>{kr(i['amount'], '')}</b></div>" for i in items)
        out.append(f"<section><p class=label>Avvik å se på</p><div class=rows>{rows}</div></section>")
    else:
        out.append("<section><p class=label>Avvik å se på</p><p class=muted>Ingenting uvanlig.</p></section>")
    if month.get("uncategorized"):
        n = len(month["uncategorized"])
        out.append(f"<p class='muted small'>{n} {'transaksjon' if n == 1 else 'transaksjoner'} er uten kategori.</p>")
    return shell("/maned", "".join(out), today, ask)


def prose(text):
    """Svaret fra Claude som HTML: avsnitt, punktlister og **uthevet**. Alt
    annet vises som det står, og ingenting i teksten kan bli til HTML."""
    out = []
    for block in re.split(r"\n\s*\n", (text or "").strip()):
        lines = [re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(line.strip())) for line in block.splitlines()]
        lines = [re.sub(r"^#+\s*", "", line) for line in lines if line]
        if not lines:
            continue
        if all(re.match(r"[-•*]\s+", line) for line in lines):
            out.append("<ul>" + "".join(f"<li>{re.sub(r'^[-•*]\s+', '', line)}</li>" for line in lines) + "</ul>")
        else:
            out.append("<p>" + "<br>".join(lines) + "</p>")
    return "".join(out)


def ask(rows, enabled, draft, error, today, live=None):
    """«Spør»: feltet, det siste svaret og de tidligere. `rows` er
    spørsmålene, nyeste først, og `live` det Claude har skrevet så langt på
    det som ventes. Mens et svar ventes, henter skriptet det løpende; uten
    JavaScript laster siden seg selv på nytt hvert tredje sekund."""
    if not enabled:
        body = ("<section><p class=label>Spør</p><p>«Spør» er ikke satt opp. Tjenesten trenger Claude Code "
                "i imaget og en innlogging (se <code>server/README.md</code>).</p></section>")
        return shell("/spor", body, today)
    waiting = bool(rows) and rows[0]["status"] == "venter"
    chips = "".join(f"<a href='/spor?q={esc(quote(q))}'>{esc(q)}</a>" for q in ASK_EXAMPLES)
    out = ["<section><p class=label>Spør</p>"
           "<form class=ask method=post action=/spor>"
           f"<textarea name=q rows=2 maxlength=800 required enterkeyhint=send aria-label='Spørsmålet ditt' "
           f"placeholder='Spør om økonomien din'>{esc(draft)}</textarea><button>Spør</button></form>"
           + (f"<p class=neg>{esc(error)}</p>" if error else "")
           + (f"<div class=chips>{chips}</div>" if not rows and not draft else "")
           + "</section>"]
    if rows:
        out.append(f"<section id=svar{' data-wait' if waiting else ''}>{answer_card(rows[0], live)}</section>")
    if len(rows) > 1:
        older = "".join(
            f"<details><summary><span>{esc(r['question'])}</span>"
            f"<span class='muted small'>{esc(day_month(r['at']))}</span></summary>"
            f"<div class=answer>{answer_body(r)}</div></details>" for r in rows[1:])
        out.append(f"<section><p class=label>Tidligere</p>{older}</section>")
    out.append("<p class='muted small'>Claude svarer med tall fra Tally og kan bare lese. Spørsmålet og tallene "
               "som hentes, sendes til Anthropic. Ingen investeringsråd.</p>")
    head = "<noscript><meta http-equiv=refresh content='3;url=/spor'></noscript>" if waiting else ""
    return shell("/spor", "".join(out), today, True, head)


def answer_body(row, live=None):
    if row["status"] == "venter":
        live = live or {}
        text = (live.get("text") or "").strip()
        tool = (live.get("tool") or "").rsplit("__", 1)[-1]
        reading = ASK_READING.get(tool)
        doing = (f"Leser {reading} …" if reading else "Claude tenker …" if tool == "tenker"
                 else "Claude skriver …" if text else "Claude henter tallene …")
        return (prose(text) if text else "") + f"<p class=wait>{esc(doing)}</p>"
    if row["status"] == "feil":
        return f"<p class=neg>{esc(row['answer'])}</p>"
    return prose(row["answer"])


def answer_card(row, live=None):
    return f"<div class=answer><p class=q>{esc(row['question'])}</p>{answer_body(row, live)}</div>"

"""Sidene eieren ser: oversikten, og én side bak hver linje på den.

Rene funksjoner fra ferdig regnede tall til HTML. Ingenting regnes ut her
som ikke allerede står i svarene fra banksync (goals_now, net_worth,
month_summary, anomalies): koden regner, sidene viser. Ingen eksterne
ressurser, så siden virker på telefonen over tailnettet og ingenting hentes
utenfra.

Designet er tekst, tall og luft: ett stort tall per side, og resten som
linjer med navn til venstre og tall til høyre. Ingen bokser, rammer eller
faner. Den eneste fargen er streken som viser framdrift.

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
:root{--bg:#f5f0e8;--ink:#2b2520;--muted:#857b6f;--line:#e2d9cb;--field:#ece5d9;--accent:#da7756;--neg:#9a3412}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.4 system-ui,-apple-system,Inter,sans-serif;
font-variant-numeric:tabular-nums;-webkit-text-size-adjust:100%}
main{max-width:28rem;margin:0 auto;padding:calc(1rem + env(safe-area-inset-top)) 1.5rem
calc(3rem + env(safe-area-inset-bottom))}
a{color:inherit}
.muted{color:var(--muted)}.small{font-size:.85rem}.neg{color:var(--neg)}
.back{display:inline-flex;align-items:center;min-height:44px;color:var(--muted);text-decoration:none;font-size:.9rem}
.hero{display:block;text-decoration:none;margin:1.5rem 0 2.5rem}
.home .hero{margin-top:4.5rem}
.hero small{display:block;color:var(--muted);font-size:.95rem}
.hero strong{display:block;font-size:3rem;font-weight:600;line-height:1.1;letter-spacing:-.035em;margin:.2rem 0 .3rem}
.meter{height:3px;border-radius:2px;background:var(--line);margin-top:1.1rem}
.meter i{display:block;height:100%;border-radius:2px;background:var(--accent)}
.list,.groups{margin:0 0 2rem}
.list>*,summary{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;min-height:44px;
padding:.6rem 0;text-decoration:none}
.list b,summary b{font-weight:500;white-space:nowrap}
summary .small{white-space:nowrap}
.list>a>span:first-child{flex:1}
.list>a::after{content:"›";color:var(--muted)}
.list .meter{display:block;min-height:0;padding:0;margin:-.2rem 0 .8rem}
.h{color:var(--muted);font-size:.9rem;margin:0 0 .2rem}
summary{cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}
details .list{margin:0 0 .6rem;padding-left:1rem;color:var(--muted);font-size:.9rem}
details .list>*{min-height:0;padding:.3rem 0}
svg.chart{display:block;width:100%;height:120px}
.scrub{touch-action:pan-y;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;margin:-2.1rem 0 2.5rem}
.scrub output{display:block;min-height:1.4em;margin-bottom:1.2rem;color:var(--muted)}
.plot{position:relative}
.cursor{position:absolute;top:0;bottom:0;width:0;border-left:1px solid var(--line);pointer-events:none}
.cursor::after{content:"";position:absolute;left:-4.5px;top:var(--y);width:8px;height:8px;margin-top:-4px;
border-radius:50%;background:var(--accent)}
form.ask{display:flex;align-items:flex-end;background:var(--field);border-radius:14px;padding:0 .3rem 0 1rem}
form.ask:focus-within{outline:2px solid var(--accent)}
form.ask input,form.ask textarea{flex:1;min-width:0;font:inherit;color:inherit;background:none;border:0;outline:0;
padding:.8rem 0;min-height:48px;resize:none}
form.ask button{font:inherit;font-weight:600;color:var(--accent);background:none;border:0;padding:0 .8rem;
min-height:48px;cursor:pointer}
.chips{margin-top:1rem}
.chips a{display:block;padding:.45rem 0;color:var(--muted);text-decoration:none}
.answer{margin:2.5rem 0}
.answer p,.answer ul{margin:.7rem 0 0}.answer ul{padding-left:1.2rem}
.answer .q{margin:0;font-weight:600}
.wait{color:var(--muted)}
details .answer{margin:0 0 1.2rem}
.pager{display:flex;justify-content:space-between}
.pager a{display:inline-flex;align-items:center;min-height:44px;color:var(--muted);text-decoration:none}
.foot{margin-top:3rem}
.foot a{display:inline-flex;align-items:center;min-height:44px;text-decoration:none}
[hidden]{display:none!important}
@view-transition{navigation:auto}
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


def shell(body, back=True, head=""):
    """Rammen rundt hver side. Oversikten har ingen meny; sidene bak den
    har én lenke tilbake. `head` er ekstra i hodet, f.eks. en ny lasting."""
    top = "<a class=back href=/>‹ Oversikt</a>" if back else ""
    return ("<!doctype html><html lang=nb><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<meta name=referrer content=same-origin>{APP_HEAD}{head}<title>Tally</title>"
            f"<style>{CSS}</style><main{'' if back else ' class=home'}>{top}{body}</main></html>")


def hero(label, value, sub="", href=None, extra=""):
    """Det ene store tallet på siden, med en stille linje over og under."""
    tag, link = ("a", f" href='{href}'") if href else ("div", "")
    return (f"<{tag} class=hero{link}><small>{esc(label)}</small><strong>{value}</strong>"
            + (f"<small>{sub}</small>" if sub else "") + extra + f"</{tag}>")


def row(label, value="", href=None, cls=""):
    """Én linje: navn til venstre, tall til høyre. Med `href` åpner den en side."""
    tag, link = ("a", f" href='{href}'") if href else ("div", "")
    return f"<{tag}{link}><span>{label}</span><b{f' class={cls}' if cls else ''}>{value}</b></{tag}>"


def meter(share, label):
    width = max(0, min(100, round((share or 0) * 100)))
    return f"<div class=meter role=img aria-label='{esc(label)}'><i style='width:{width}%'></i></div>"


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


def chart(values, label, texts=None, idle=""):
    """En tynn strek, uten akser og fyll. Skalert mellom laveste og høyeste
    verdi, med litt luft, så en jevn stigning ikke ser flat ut. Med `texts`
    (én ferdig tekst per verdi) kan grafen dras i: skriptet viser teksten
    for punktet under fingeren, og `idle` står der ellers."""
    keep = [i for i, v in enumerate(values) if v is not None]
    vals = [values[i] for i in keep]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    w, h, pad = 342, 120, 6
    pts = [(round(i * w / (len(vals) - 1), 1), round(pad + (h - 2 * pad) * (1 - (v - lo) / span), 1))
           for i, v in enumerate(vals)]
    line = " ".join(f"{'M' if i == 0 else 'L'}{x} {y}" for i, (x, y) in enumerate(pts))
    svg = (f"<svg class=chart role=img aria-label='{esc(label)}' viewBox='0 0 {w} {h}' preserveAspectRatio=none>"
           f"<path d='{line}' fill=none stroke='var(--accent)' stroke-width=2 stroke-linejoin=round "
           "stroke-linecap=round vector-effect=non-scaling-stroke /></svg>")
    if not texts:
        return svg
    data = [[round(x / w * 100, 2), round(y / h * 100, 2), texts[i]] for (x, y), i in zip(pts, keep)]
    return (f"<div class=scrub data-pts='{esc(json.dumps(data, ensure_ascii=False))}'><output>{esc(idle)}</output>"
            f"<div class=plot>{svg}<i class=cursor hidden></i></div></div>")


def primary_goal(goals):
    """Hovedmålet er det største: det er det oversikten handler om."""
    return max(goals, key=lambda g: g.get("target") or 0) if goals else None


def goal_hero(g, href=None):
    when = g.get("projected_date")
    sub = f"{pct(g.get('progress'))} av {kr(g['target'])}"
    if when and href:
        sub += f" · i mål {esc(MONTHS[int(when[5:7]) - 1])} {esc(when[:4])}"
    return hero(g["name"], kr(g["current"]), sub, href, meter(g.get("progress"), f"{pct(g.get('progress'))} av målet"))


def home(goals, month, anomalies, wealth_now, ask=False):
    """Oversikten: målet stort, og én linje for hver side bak den."""
    g = primary_goal(goals)
    if g:
        out = [goal_hero(g, "/mal")]
    else:
        out = ["<div class=hero><small>Mål</small><p>Ingen mål er lagt inn ennå. Legg inn ett under "
               "<a href=/oppsett>Oppsett</a>, eller be Claude om det (verktøyet <code>set_goal</code>).</p></div>"]
    rows = [row(esc(o["name"]), f"{kr(o['current'], '')} av {kr(o['target'])}", "/mal") for o in goals if o is not g]
    if wealth_now and wealth_now.get("parts"):
        rows.append(row("Formue", kr(wealth_now["total"]), "/formue"))
    if month:
        own = month.get("own") or {}
        m = esc(month["month"])
        rows.append(row(f"Til overs i {MONTHS[int(month['month'][5:7]) - 1]}",
                        kr(own.get("netto", month["totals"].get("netto"))), f"/maned?m={m}"))
        n = len((anomalies or {}).get("items", []))
        if n:
            rows.append(row(f"<span class=muted>{n} avvik å se på</span>", "", f"/maned?m={m}"))
    out.append(f"<div class=list>{''.join(rows)}</div>")
    if ask:
        out.append("<form class=ask method=post action=/spor>"
                   "<input name=q maxlength=800 required autocomplete=off enterkeyhint=send "
                   "aria-label='Spør om økonomien din' placeholder='Spør om økonomien din'>"
                   "<button>Spør</button></form>")
    out.append("<p class='foot muted small'><a href=/oppsett>Oppsett</a></p>")
    return shell("".join(out), back=False)


def goal_page(goals):
    """Målene: hovedmålet med utviklingen og tempoet, og de andre under."""
    g = primary_goal(goals)
    if not g:
        return shell("<div class=hero><small>Mål</small><p>Ingen mål er lagt inn ennå.</p></div>")
    series = g.get("series", [])
    when = g.get("projected_date")
    pace = g.get("pace_12m") if g.get("pace_12m") is not None else g.get("pace_6m")
    out = [goal_hero(g),
           chart([p["value"] for p in series], f"{g['name']}: utvikling ved månedsskiftene",
                 [f"{day_month(p['date'])} {p['date'][:4]}: {kr(p['value'])}" for p in series])]
    rows = [row("Tempo siste år", kr(pace, " kr/mnd")),
            row("Anslått i mål", esc(f"{MONTHS[int(when[5:7]) - 1]} {when[:4]}") if when else "–")]
    if g.get("needed_per_month") is not None:
        rows.append(row(f"For å rekke {esc(month_name(g['target_date']))}",
                        kr(g["needed_per_month"], " kr/mnd")))
    out.append(f"<div class=list>{''.join(rows)}</div>")
    others = "".join(row(esc(o["name"]), f"{kr(o['current'], '')} av {kr(o['target'])}")
                     + meter(o.get("progress"), f"{pct(o.get('progress'))} av målet") for o in goals if o is not g)
    if others:
        out.append(f"<p class=h>Andre mål</p><div class=list>{others}</div>")
    return shell("".join(out))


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


def wealth(series):
    """Formuen: totalen i dag, endringen siden forrige månedsskifte, og delene."""
    if not series:
        return shell("<div class=hero><small>Formue</small><p>Ingen tall ennå.</p></div>")
    now = series[-1]
    ch = now.get("change")
    since = ""
    if ch:
        since = (f"{'−' if ch['amount'] < 0 else '+'}{kr(abs(ch['amount']))} siden {day_month(ch['since'])}"
                 + (", uten det som er lagt inn etterpå" if ch["new"] else ""))
    out = [hero("Formue", kr(now["total"])),
           chart([s["total"] for s in series], "Formue ved månedsskiftene",
                 [f"{day_month(s['date'])} {s['date'][:4]}: {kr(s['total'])}" for s in series], since)]
    rows = []
    for name, parts in group_parts(now["parts"]):
        inner = "".join(row(esc(p["name"]), kr(p["value"], "")) for p in sorted(parts, key=lambda p: -abs(p["value"])))
        rows.append(f"<details><summary><span>{esc(name)}</span><b>{kr(sum(p['value'] for p in parts), '')}</b>"
                    f"</summary><div class=list>{inner}</div></details>")
    out.append(f"<div class=groups>{''.join(rows)}</div>")
    return shell("".join(out))


def month_page(month, anomalies, prev, nxt, partial=False):
    """Måneden: til overs (eierens andel der felleskontoer er satt), inn og
    ut, forbruket per kategori og avvikene. `partial` er en måned som ikke
    er over: da mangler ofte lønn eller faste trekk, og siden sier «så langt»."""
    own = month.get("own") or {}
    tot = month["totals"]
    ut = own.get("forbruk", tot.get("forbruk"))
    rate = own.get("sparerate", tot.get("sparerate"))
    out = [hero(f"Til overs {'så langt ' if partial else ''}i {month_name(month['month'])}",
                kr(own.get("netto", tot.get("netto"))), f"Sparerate {pct(rate)}" if rate is not None else ""),
           "<div class=list>"
           + row("Inn", kr(own.get("inntekt", tot.get("inntekt")), ""))
           + row("Ut", kr(abs(ut) if ut is not None else None, ""))
           + row("Til sparing", kr(abs(own.get("sparing", tot.get("sparing")) or 0), "")) + "</div>"]
    spend = sorted(((n, c) for n, c in month["categories"].items() if c["type"] == "forbruk" and c["sum"] < 0),
                   key=lambda x: x[1]["sum"])
    if spend:
        rows = "".join(row(esc(n), kr(abs(c["sum"]), "")) for n, c in spend)
        note = ("<p class='muted small'>Kategoriene viser hele husholdningens kontoer. Tallene øverst er din andel."
                "</p>" if own.get("shared_accounts") else "")
        out.append(f"<p class=h>Forbruk</p><div class=list>{rows}</div>{note}")
    items = (anomalies or {}).get("items", [])
    if items:
        rows = "".join(
            row(f"{esc((i.get('merchant') or i.get('text') or '').capitalize())}<br><span class='muted small'>"
                f"{esc(i['why'].capitalize())}, {esc(day_month(i['booking_date']))}</span>", kr(i["amount"], ""))
            for i in items)
        out.append(f"<p class=h>Avvik å se på</p><div class=list>{rows}</div>")
    if month.get("uncategorized"):
        n = len(month["uncategorized"])
        out.append(f"<p class='muted small'>{n} {'transaksjon' if n == 1 else 'transaksjoner'} er uten kategori.</p>")
    out.append("<div class=pager>"
               f"<a href='/maned?m={esc(prev)}'>‹ {esc(MONTHS[int(prev[5:7]) - 1])}</a>"
               + (f"<a href='/maned?m={esc(nxt)}'>{esc(MONTHS[int(nxt[5:7]) - 1])} ›</a>" if nxt else "")
               + "</div>")
    return shell("".join(out))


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


def ask(rows, enabled, draft, error, live=None):
    """«Spør»: feltet, det siste svaret og de tidligere. `rows` er
    spørsmålene, nyeste først, og `live` det Claude har skrevet så langt på
    det som ventes. Mens et svar ventes, henter skriptet det løpende; uten
    JavaScript laster siden seg selv på nytt hvert tredje sekund."""
    if not enabled:
        return shell("<div class=hero><small>Spør</small><p>«Spør» er ikke satt opp. Tjenesten trenger Claude Code "
                     "i imaget og en innlogging (se <code>server/README.md</code>).</p></div>")
    waiting = bool(rows) and rows[0]["status"] == "venter"
    chips = "".join(f"<a href='/spor?q={esc(quote(q))}'>{esc(q)}</a>" for q in ASK_EXAMPLES)
    out = ["<form class=ask method=post action=/spor style='margin-top:1.5rem'>"
           f"<textarea name=q rows=2 maxlength=800 required enterkeyhint=send aria-label='Spørsmålet ditt' "
           f"placeholder='Spør om økonomien din'>{esc(draft)}</textarea><button>Spør</button></form>"
           + (f"<p class=neg>{esc(error)}</p>" if error else "")
           + (f"<div class=chips>{chips}</div>" if not rows and not draft else "")]
    if rows:
        out.append(f"<section id=svar{' data-wait' if waiting else ''}>{answer_card(rows[0], live)}</section>")
    if len(rows) > 1:
        older = "".join(
            f"<details><summary><span>{esc(r['question'])}</span>"
            f"<span class='muted small'>{esc(day_month(r['at']))}</span></summary>"
            f"<div class=answer>{answer_body(r)}</div></details>" for r in rows[1:])
        out.append(f"<p class=h>Tidligere</p>{older}")
    out.append("<p class='foot muted small'>Claude svarer med tall fra Tally og kan bare lese. Spørsmålet og tallene "
               "som hentes, sendes til Anthropic. Ingen investeringsråd.</p>")
    head = "<noscript><meta http-equiv=refresh content='3;url=/spor'></noscript>" if waiting else ""
    return shell("".join(out), head=head)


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

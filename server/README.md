# Tally-serveren

Eierens økonomitjeneste, hjemme i homelab-klusteret: bank og kort via PSD2
(Enable Banking, bare lesing), verdier utenfor PSD2 (fond, pensjon, lån,
bolig), kategorier, faste trekk, avvik og formue over tid. Én Python-fil
(`banksync.py`, navnet fra før flyttingen) med SQLite i volumet.

Flyttet hit fra Homelab-repoet 7. des. 2026 (eierens valg: «Tally eier
alt»). Homelab har bare manifestene (`kubernetes/apps/finance/`) og pinner
en `sha-`-tagg av `ghcr.io/chaerem/tally`. Hele Tally er nå denne ene
tjenesten: investeringsdelen fra den gamle nettleserappen (hendelseslogg,
XIRR, FIFO, utbytte, VPS-import) bor her, og appen selv er fjernet.

**Repoet er offentlig. Koden ligger her, dataene aldri.** Alt personlig
(nøkkelpar, samtykker, transaksjoner, beholdninger, regler) bor i volumet
hjemme. `scripts/data-guard.sh` stopper databaser, nøkler, eksporter og
kontonumre i CI. Testdata er oppdiktet.

```bash
pip install -r server/requirements.txt
python3 -m unittest discover -s server -p 'test_*.py'   # testene, uten nett
DATA_DIR=/tmp/tally python3 server/banksync.py   # lokalt på :8080
```

Endepunktene står i toppen av `banksync.py`.

## Sidene

Tjenesten viser sine egne sider (`views.py`), uten noe hentet utenfra, så
de virker på telefonen over tailnettet. De virker uten JavaScript; et lite
skript (`/app.js`) gjør grafene til å dra i og viser svaret i «Spør» mens
det skrives. Siden kan legges på hjemskjermen (Del → Legg til på
Hjem-skjerm) og åpnes da som en app, med eget ikon.

Det er én oversikt og én side bak hver linje på den, uten faner:

- `/` **Oversikten**: hovedmålet (det største) som ett stort tall, og én
  linje hver for andre mål, formuen og forrige hele måned. Feltet nederst
  er «Spør».
- `/mal` **Målene**: utviklingen, tempoet og når målet nås med samme tempo.
- `/formue` **Formue**: totalen i dag, siste år og delene, gruppert i bank,
  investeringer, pensjon, bolig og lån. Endringen siden forrige månedsskifte
  regnes uten poster som er lagt inn etterpå.
- `/maned` **Måned** (`?m=ÅÅÅÅ-MM`): til overs, inn og ut (eierens andel),
  forbruk per kategori og avvik. Forrige hele måned vises først; den
  inneværende merkes «så langt».
- `/spor` **Spør**: still et spørsmål, Claude svarer med tall herfra (se
  «Spør» under; bare når en innlogging er satt opp).
- `/oppsett`: status, samtykker, data utenfor bankene og skjemaene.

Sidene regner ikke selv. Tallene kommer fra de samme funksjonene som API-et
og MCP-verktøyene bruker. For å se dem uten ekte data:

    DATA_DIR=/tmp/tally-demo PORT=8099 python3 demo.py

## Spør

`/spor` **Spør** lar eieren stille et spørsmål på siden («Hva brukte jeg mest
på forrige måned?») og få svar fra Claude. Koden regner, Claude tolker:
svaret bygger på de samme tallene som sidene viser.

- Tjenesten kjører Claude Code uten skjerm (`claude -p`, i imaget) med
  eierens egen innlogging i miljøet: `CLAUDE_CODE_OAUTH_TOKEN` fra
  `claude setup-token` (Pro/Max-abonnementet, ett år) eller
  `ANTHROPIC_API_KEY`. Uten en av dem er «Spør» av, og feltet vises ikke.
- Claude får **bare leseverktøyene**: ingen innebygde verktøy (shell, filer,
  nett), og MCP-veien den får (`/mcp/les`) har ikke endringsverktøyene i det
  hele tatt. Et spørsmål på siden kan altså aldri endre noe.
- Spørsmålet og tallene Claude henter, sendes til Anthropic. Ingenting annet
  forlater tjenesten. Spørsmål og svar lagres i volumet (de siste 30).
- Ett spørsmål om gangen. Siden viser hva Claude gjør (leser, tenker,
  skriver) og svaret mens det skrives. Det meste av ventetiden er tenking,
  og teksten kommer ofte i ett jafs etterpå. Uten JavaScript laster siden
  seg selv på nytt til svaret står der.
- Svarene Claude får fra `/mcp/les` er kompakte og uten listene med
  enkeltposter bak hver sum, så de ikke blir for store for Claude Code.
  Postene hentes med `transactions`.
- Claude Code trenger en skrivbar `/tmp` (eller `ASK_HOME`). Minnet er målt
  til rundt 140 MB på det meste mens den svarer. `ASK_MODEL` velger modell,
  `ASK_EFFORT` innsats (`low` til `max`; lavere gir kortere tenkepause) og
  `ASK_TIMEOUT` sekunder. Loggen får én linje per svar med tider og antall,
  aldri innhold.
- Tokenet fra `setup-token` varer ett år. Når det byttes, byttes det også der
  denne tjenesten får det fra.

## Investeringshovedboka

Fond og aksjer føres som hendelser (`ledger.py`): kjøp, salg, utbytte,
tilbakebetaling av innbetalt kapital, skatt, gebyr, rente, innskudd, uttak,
splitt og flytting. Beholdningen, kostprisen (FIFO), urealisert og
realisert gevinst og årlig avkastning (XIRR) regnes ut hver gang, aldri
lagret. Det er Tallys opprinnelige idé, nå på serveren.

- **Les inn en Nordnet-eksport.** PDF-en (Transaksjoner → Eksporter) gjøres
  om til tekst der fila er, og sendes som kropp. Se alltid først med
  `dry_run=1`, og les advarslene:
  ```bash
  pdftotext -layout transaction-export.pdf - |
    curl -s --data-binary @- -H 'Sec-Fetch-Site: same-origin' \
      'https://finance.<tailnet>/ledger/import?format=nordnet-pdf&account=Nordnet%20ASK&dry_run=1'
  ```
  Uten `dry_run` lagres hendelsene. Samme fil to ganger gir ingen duplikater.
  CSV-eksporten (`format=nordnet-csv`) virker på samme måte, og det samme
  gjør sikkerhetskopien fra den gamle Tally-appen (`format=tally-json`), så
  det som bare ligger i en nettleser, kan flyttes hjem. Transaksjonseksporten
  fra VPS Investortjenester leses med `format=vps-xlsx`.
- **Navngi papirene:** `POST /ledger/instrument` (key = ISIN, symbol =
  Yahoo-symbolet, f.eks. `0P0000XXXX.IR` for et fond). Uten symbol er
  verdien ukjent, og det står som en advarsel.
- **Rett feil** med `POST /ledger/void` (id) og før hendelsen på nytt.
  Ingenting slettes.
- **`/api/portfolio`** er svaret på «hvordan går det med investeringene»:
  per papir, per konto og totalt, med `warnings` (salg uten kjøp, manglende
  kurs, negativ kontantsaldo, kurs eldre enn en uke). Les advarslene før du
  bruker tallene. `xirr_account` krever at innskuddene er ført;
  `xirr_securities` regner bare på papirene.
- **`/api/gains?year=`** er grunnlag å kontrollere skattemeldingen mot, ikke
  en skatteberegning (ASK, fritaksmetoden og skjermingsfradrag er ikke med).
- Når hovedboka dekker en konto, skal den gamle andelsraden for samme konto
  (`/api/positions`) slettes, ellers telles verdien to ganger. Tjenesten
  varsler om det.

## MCP: Tally som verktøy for Claude

`POST /mcp` er en MCP-server (Streamable HTTP, uten tilstand, prøvd mot
den offisielle Python-klienten). Den gir de samme lesingene og endringene
som JSON-API-et som verktøy, med reglene under som `instructions`, så en
agent slipper curl. Lesingene er merket `readOnlyHint`. Endringene går
gjennom samme `change()` som skjemaene og logges som «… via mcp».

```bash
claude mcp add --transport http tally https://finance.<tailnet>.ts.net/mcp
```

Tailnettet er porten, som for resten av tjenesten. En nettside kan ikke
bruke eierens nettleser mot den (Origin sjekkes).

## For AI-agenter

Tjenesten er bygget for at en agent skal hjelpe til (eieren, 7. des. 2026).
Grunnregelen er at **koden regner, agenten tolker**: tall som skal være like
fra gang til gang, regnes ut av tjenesten, ikke av modellen.

- **Start med `/api/summary?month=ÅÅÅÅ-MM`.** Inntekt, forbruk, sparing og
  overføringer per kategori, med transaksjonene bak hvert tall
  (`[konto, id]`) og lista over det som ikke har kategori.
  `/api/transactions/categorized` sier for hver transaksjon hvorfor den har
  sin kategori: en regel, en overstyring eller en egen overføring.
- **Månedssjekken** bygger på `/api/summary`, `/api/recurring` (faste trekk
  med prisendring og status aktiv/uteblitt/avsluttet), `/api/anomalies`
  (doble trekk, gebyrer, uvanlig store kjøp, nye mottakere) og
  `/api/networth` (formuen ved hvert månedsskifte, med delene, så fortegnet
  på et kredittkort kan sjekkes).
- **Egne overføringer** (samme beløp ut av én egen konto og inn på en annen
  innen tre dager, også innbetaling av et koblet kredittkort) er aldri
  forbruk. Penger til en konto som ikke er koblet (megler, kort utenfor
  PSD2), trenger en regel med en kategori av type `sparing` eller
  `overføring`.
- **Kategoriene er data.** Regler (`POST /rule`: regulært uttrykk mot
  motpart og tekst, lavest prioritet vinner), typen til en kategori
  (`POST /category`) og overstyring av én transaksjon (`POST /override`).
  En regel gjelder hele historikken, så rett med en regel heller enn mange
  overstyringer.
- **Eierens egen del** står i `own` i sammendraget: felleskontoene (faktumet
  `felleskontoer`, en liste med kontonavn) telles med hans andel
  (`felleskonto.andel`, ellers `boliglan.andel`), uten den andres innskudd,
  og renten på lånene regnes ut av lånemodellen og telles som forbruk.
  `totals` er husstanden. Sparerate = netto / inntekt.
- **Husstandsfakta** (`/api/facts`, `POST /fact`): eierandeler, delte lån og
  lignende som alle analyser skal bruke likt. Les dem før du regner på
  formue.
- **Hva en agent kan endre:** regler, kategorier, overstyringer, fakta,
  andeler, lån og verdier. Alt står i `/api/events` med hvem som gjorde
  det. Bankdataene er bare til lesing, og samtykkene kan ikke flytte penger.
  Oppsett og samtykker er eierens (`is_owner`).
- **Svarene** er fakta og regnestykker. Ingen personlige investeringsråd.
  Tallene står aldri i repoet, issues, PR-er eller prosjektminnet. Dette
  repoet er offentlig.

## Oppsett

Driftsoppskriften (Enable Banking-appen, BankID-samtykket, fornyelse og
backup) står i Homelab-repoet, `docs/finance.md`.

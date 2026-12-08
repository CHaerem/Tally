# CLAUDE.md

Veiledning for Claude Code i dette repoet.

## Hva Tally er

**Tally** er eierens egen økonomitjeneste. Den leser bankene hans over PSD2
(bare lesing), fører fond og aksjer som en hendelseslogg og regner ut
faktisk avkastning, og viser mål, formue og måneden på sine egne sider.
Serveren er Python med SQLite i et volum og kjører i homelab-klusteret hans
(`server/README.md`). Eieren bruker Tally mest gjennom Claude.

Tally var først en nettleserapp (PWA på GitHub Pages). Den ble fjernet i
desember 2026, etter at eieren 7. des. bestemte at Tally eier all
økonomien og 8. des. at appen er serverens egne sider. Ideene derfra bor i
`server/ledger.py` og `server/importers.py`. Ikke bygg en egen klient igjen.

## Regler som alltid gjelder

- **Repoet er offentlig. Koden ligger her, dataene aldri.** Ingen ekte
  transaksjoner, saldoer, beholdninger, kontonumre, navn eller eksporter i
  commits, issues eller PR-er. Testdata er oppdiktet.
  `scripts/data-guard.sh` kjører i CI.
- **Koden regner, agenten tolker.** Tall som skal være like hver gang
  (sammendrag, avkastning, formue) kommer fra serveren, aldri fra en modell.
  Sidene regner ikke selv: de viser det API-et og MCP-verktøyene også gir.
- **Bare lesing mot bankene.** Ingenting skal kunne starte en betaling
  eller en handel.
- **Ingen personlige investeringsråd** i funksjoner eller tekst. Fakta og
  regnestykker.
- **Avkastning lagres aldri.** Beholdning, kostpris, gevinst og avkastning
  regnes ut fra hendelsene hver gang.

## Kommandoer

```bash
pip install -r server/requirements.txt
python3 -m unittest discover -s server -p 'test_*.py'   # må være grønn før push
scripts/data-guard.sh                                    # må være grønn før push
python3 server/demo.py                                   # sidene på oppdiktede data
DATA_DIR=/tmp/tally python3 server/banksync.py           # tjenesten lokalt på :8080
```

Testene trenger ikke nett. Kurser (Yahoo) og Claude Code («Spør») er byttet
ut med falske i testene.

## Filene

```
server/
├── banksync.py       # tjenesten: PSD2-henting, kategorier, faste trekk, avvik,
│                     # formue, mål, JSON-API, MCP (/mcp og /mcp/les), «Spør»
├── ledger.py         # investeringshovedboka: hendelser, FIFO, XIRR
├── importers.py      # nordnet-pdf, nordnet-csv, vps-xlsx, tally-json
├── views.py          # sidene: oversikten (/) og Mål, Formue, Måned, Spør bak den
├── demo.py           # sidene med oppdiktede data
├── test_banksync.py  # tester, også HTTP og MCP
├── test_ledger.py
├── Dockerfile        # python-slim + Claude Code for «Spør»
└── README.md         # alt om tjenesten, også «For AI-agenter»
scripts/data-guard.sh # stopper data i et offentlig repo
```

Endepunktene står i toppen av `banksync.py`. Navnet `banksync` er fra før
serveren flyttet hit fra Homelab-repoet.

## Sidene og designet

Server-rendret HTML uten eksterne ressurser, så sidene virker på telefonen
over tailnettet og ingen tall forlater huset. iPhone er hovedmålet: 44 px
trykkflater og safe areas.

**App-følelse, ikke SPA (eieren, 8. des. 2026).** Sidene virker uten
JavaScript. Det ene lille skriptet (`APP_JS` i `views.py`) legger bare til
det som gjør dem mer som en app: grafen kan dras i, og svaret i «Spør»
kommer løpende. Det viser tekst serveren har laget og regner aldri selv.
Tally kan legges på hjemskjermen (manifest og ikon lages av serveren), og
overgangene mellom sidene er nettleserens egne. Ikke bygg en egen klient
med byggesteg, og ikke la skriptet vokse til en.

- **Drastisk enkelt (eieren, 8. des. 2026).** Tekst, tall og luft. Ett stort
  tall per side, og resten som linjer med navn til venstre og tall til
  høyre. Ingen faner, bokser, rammer, stolper eller fylte grafer. Oversikten
  har én linje per side bak den, og sidene har én lenke tilbake. Før noe
  nytt legges på en side: kan det heller være et svar i «Spør»?
- **Varm palett:** sandfarget bakgrunn (`#f5f0e8`), terrakotta som aksent
  (`#da7756`). Aksenten er den eneste fargen: streken som viser framdrift,
  grafen og «Spør». Rødt brukes bare for feil.
- **Norsk bokmål** i all tekst brukeren ser. Beløp i kroner med norsk
  tallformat.
- **«Spør»** kjører Claude Code uten skjerm med bare leseverktøyene
  (`/mcp/les`), så et spørsmål kan aldri endre noe. Den er av og skjult når
  ingen innlogging står i miljøet.

## Fra kode til drift

- `.github/workflows/server.yml` tester og bygger imaget i hver PR, og
  publiserer `ghcr.io/chaerem/tally:sha-<commit>` fra main (amd64 og arm64).
- Homelab-repoet har manifestene (`kubernetes/apps/finance/`) og pinner
  taggen. En ny versjon i drift er en PR der som bytter taggen.
- Eieren merger PR-ene i dette repoet selv.
- Driftsoppskriften (samtykker, backup, tokenet til «Spør») står i
  Homelab, `docs/finance.md`.

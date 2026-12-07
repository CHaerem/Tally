# Tally-serveren

Eierens økonomitjeneste, hjemme i homelab-klusteret: bank og kort via PSD2
(Enable Banking, bare lesing), verdier utenfor PSD2 (fond, pensjon, lån,
bolig), kategorier, faste trekk, avvik og formue over tid. Én Python-fil
(`banksync.py`, navnet fra før flyttingen) med SQLite i volumet.

Flyttet hit fra Homelab-repoet 7. des. 2026 (eierens valg: «Tally eier
alt»). Homelab har bare manifestene (`kubernetes/apps/finance/`) og pinner
en `sha-`-tagg av `ghcr.io/chaerem/tally`. Neste steg er redesignet: hele
Tally som én tjeneste, med investeringsdelen fra PWA-en (hendelseslogg,
XIRR, FIFO, utbytte, VPS-import) flyttet inn her.

**Repoet er offentlig. Koden ligger her, dataene aldri.** Alt personlig
(nøkkelpar, samtykker, transaksjoner, beholdninger, regler) bor i volumet
hjemme. `scripts/data-guard.sh` stopper databaser, nøkler, eksporter og
kontonumre i CI. Testdata er oppdiktet.

```bash
pip install -r server/requirements.txt
python3 server/test_banksync.py          # testene, uten nett
DATA_DIR=/tmp/tally python3 server/banksync.py   # lokalt på :8080
```

Endepunktene står i toppen av `banksync.py`.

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

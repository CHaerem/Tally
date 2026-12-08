# Tally

Eierens egen økonomitjeneste: bank og kort (bare lesing, PSD2), fond og
aksjer som hendelseslogg med faktisk avkastning (FIFO og XIRR), lån, mål og
formue over tid. Den kjører hjemme, viser sine egne sider på telefonen og er
bygget for å brukes sammen med en AI-assistent.

- **Sidene** Mål, Formue, Måned og Spør er ren HTML fra serveren, uten noe
  hentet utenfra. De virker uten JavaScript, kan legges på hjemskjermen som
  en app, og et lite skript gjør grafen til å dra i og lar svar komme
  løpende.
- **Koden regner, assistenten tolker.** Alle tall kommer fra de samme
  funksjonene, enten de vises på en side, i JSON-API-et eller som
  MCP-verktøy.
- **Bare lesing mot bankene.** Ingenting her kan betale eller handle.
- **Koden ligger her, dataene aldri.** Repoet er offentlig. Alt personlig
  bor i volumet der tjenesten kjører, og `scripts/data-guard.sh` stopper
  data i CI.

Alt om tjenesten står i [`server/README.md`](server/README.md).

```bash
pip install -r server/requirements.txt
python3 -m unittest discover -s server -p 'test_*.py'   # testene, uten nett
python3 server/demo.py                                  # sidene med oppdiktede data
```

## Historikk

Tally begynte som en nettleserapp (PWA på GitHub Pages) som regnet ut
avkastning fra transaksjoner lagret i nettleseren. Ideene derfra
(hendelsesloggen, XIRR, FIFO, utbytte, import fra VPS og CSV) bor nå i
serveren, og appen ble fjernet i desember 2026. En sikkerhetskopi fra den
gamle appen kan leses inn med `format=tally-json`
(se «Investeringshovedboka» i `server/README.md`). Koden til appen finnes i
git-historikken.

#!/usr/bin/env bash
# Nekter filer som ser ut som personlige data i et offentlig repo:
# databaser, nøkler, eksporter fra bank og VPS, og kontonumre i tekst.
# Testdata skal være oppdiktet og ligge i en fil som er listet under.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

allowed='^sample-transactions\.csv$'
feil=0

forbudt=$(git ls-files | grep -Ei '\.(db|sqlite|sqlite3|pem|key|p12|xlsx|xls|pdf|csv|ofx|qif)$|(^|/)config\.json$|(^|/)data/finance' \
  | grep -Ev "$allowed" || true)
if [ -n "$forbudt" ]; then
  echo "::error::Filer som kan være personlige data:"
  echo "$forbudt"
  feil=1
fi

# Norske kontonumre (1234.56.78901) og IBAN (NO + 13 siffer) i tekst.
treff=$(git grep -nE '\b[0-9]{4}\.[0-9]{2}\.[0-9]{5}\b|\bNO[0-9]{2} ?[0-9]{4} ?[0-9]{4} ?[0-9]{3}\b' \
  -- ':!public/data' ':!package-lock.json' ':!scripts/data-guard.sh' || true)
if [ -n "$treff" ]; then
  echo "::error::Noe som ligner kontonumre:"
  echo "$treff"
  feil=1
fi

exit "$feil"

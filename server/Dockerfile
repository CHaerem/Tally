# Tally-serveren: Python-filene, tre biblioteker og Claude Code for «Spør». Multi-arch (amd64 og
# arm64), fordi klusteret velger node etter kapabilitet, ikke arkitektur.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
# Claude Code for «Spør» (README «Spør»): Anthropics signerte apt-pakke,
# stabil kanal, med nøkkelens fingeravtrykk kontrollert mot dokumentasjonen
# (code.claude.com/docs/en/setup). Uten en innlogging i miljøet startes den
# aldri, og en ny versjon kommer med neste bygg av imaget.
RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl gnupg; \
    install -d -m 0755 /etc/apt/keyrings; \
    curl -fsSL https://downloads.claude.ai/keys/claude-code.asc -o /etc/apt/keyrings/claude-code.asc; \
    GNUPGHOME="$(mktemp -d)" gpg --show-keys --with-colons /etc/apt/keyrings/claude-code.asc \
      | grep -q '^fpr:.*:31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE:'; \
    echo "deb [signed-by=/etc/apt/keyrings/claude-code.asc] https://downloads.claude.ai/claude-code/apt/stable stable main" \
      > /etc/apt/sources.list.d/claude-code.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends claude-code; \
    apt-get purge -y curl gnupg; apt-get autoremove -y; \
    rm -rf /var/lib/apt/lists/* /tmp/*; \
    command -v claude
COPY *.py /app/
# Ingen data og ingen nøkler i imaget: alt personlig lages i volumet.
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python3", "/app/banksync.py"]

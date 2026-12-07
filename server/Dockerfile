# Tally-serveren: én Python-fil og tre biblioteker. Multi-arch (amd64 og
# arm64), fordi klusteret velger node etter kapabilitet, ikke arkitektur.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY banksync.py /app/banksync.py
# Ingen data og ingen nøkler i imaget: alt personlig lages i volumet.
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python3", "/app/banksync.py"]

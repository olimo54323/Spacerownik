# Obraz aplikacji: Python 3.14 w wersji slim (Debian bez zbędnych pakietów)
FROM python:3.14-slim

# Bez plików .pyc i z logami wypisywanymi od razu (ważne dla `docker compose logs`)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Najpierw metadane projektu, potem kod; instalacja pakietu razem z zależnościami
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .
# Konfiguracja źródeł importera (spacerownik-import); po instalacji, żeby jej zmiana nie powtarzała pip install
COPY sources.toml ./
# Interfejs mapy serwowany przez aplikację pod "/" (SPACEROWNIK_WEB_DIR, domyślnie web)
COPY web ./web

# Aplikacja nie działa jako root
RUN useradd --create-home spacerownik
USER spacerownik

EXPOSE 8000
CMD ["uvicorn", "spacerownik.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
